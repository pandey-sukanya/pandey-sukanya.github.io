"""Static build; never runs uploaded TeX. Requires pandoc and Poppler."""
import hashlib, html, json, os, re, shutil, subprocess, tempfile, zipfile
from pathlib import Path
from urllib.parse import urlsplit, quote
from datetime import date
from collections import defaultdict
from xml.sax.saxutils import escape as xml
from email.utils import formatdate
from bs4 import BeautifulSoup
ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/'_site'
E=lambda x:html.escape(str(x),quote=True)
J=lambda p:json.loads(p.read_text())
STYLE_VERSION=hashlib.sha256((ROOT/'assets/style.css').read_bytes()).hexdigest()[:12]
P=J(ROOT/'content/profile.json'); SITE=os.environ.get('SITE_URL','').rstrip('/')
def run(*args,cwd=ROOT,stdin=None):
    p=subprocess.run(args,cwd=cwd,input=stdin,text=True,capture_output=True,timeout=120)
    if p.returncode: raise RuntimeError(f'{args[0]} failed in {cwd}: {p.stderr}')
    if p.stderr.strip(): print(p.stderr.strip())
    return p.stdout

def link(url,label):
    if urlsplit(url).scheme not in ('https','http','mailto'): raise ValueError(f'Invalid external URL: {url}')
    return f'<a href="{E(url)}">{E(label)}</a>'
def slug(s):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*',s): raise ValueError(f'Invalid folder name: {s}')
    return s
def write(path,data):
    p=OUT/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(data,encoding='utf-8')
def heading(key):
    return P.get('headings',{}).get(key,'')
def htag(level,value,attrs=''):
    return f'<h{level}{attrs}>{E(value)}</h{level}>' if value else ''
def render_sections(sections,posts=None):
    body=''
    for section in sections:
        body+=htag(2,section.get('heading',''))
        if section.get('type')=='recent_posts':
            body+=''.join(post_card(m) for m in (posts or [])[:5])+'<p style="margin-top:24px"><a href="blog.html">View all posts →</a></p>'
        if section.get('text'):
            body+=f'<p>{E(section["text"])}</p>'
        for r in section.get('entries',[]):
            if r.get('dates') or r.get('place'):
                body+=f'<div class="timeline"><span class="meta">{E(r.get("dates",""))}</span><div><strong>{E(r.get("title",""))}</strong><p>{E(r.get("place",""))}</p></div></div>'
            else:
                body+=f'<section class="post"><h3>{E(r.get("title",""))}</h3><p>{E(r.get("detail",""))}</p></section>'
    return body
def layout(title,body,active,depth=0,canonical=None,math=False):
    base='../'*depth or './'; nav=[('Home','index.html'),('Publications','publications.html'),('Blog','blog.html'),('Teaching','teaching.html')]+[(k.title(),k+'.html') for k in ('projects','talks') if P.get(k) or P.get(k+'_sections')]+[('CV','cv.html')]
    menu=''.join(f'<a href="{base}{path}"'+(' aria-current="page"' if name==active else '')+f'>{name}</a>' for name,path in nav)
    contacts=''.join(link(P[k] if k!='email' else 'mailto:'+P[k],label) for k,label in [('email','Email'),('scholar','Google Scholar'),('github','GitHub')] if P.get(k))
    photo=P.get('photo') or 'assets/profile.svg'
    if not (ROOT/photo).is_file() or not photo.startswith('assets/'): raise ValueError('Photo must be in assets/')
    sidebar=f'<aside class="sidebar"><img class="portrait" src="{base}{E(photo)}" alt="'+('Profile photograph' if P.get('photo') else 'Profile placeholder')+f'"><h2>{E(P["name"])}</h2><p><em>{E(P["title"])}</em></p><p>{E(P["affiliation"])}</p><div class="links">{contacts}<a href="{base}cv.html">Curriculum vitae</a><a href="{base}feed.xml">RSS feed</a></div></aside>'
    mj=f'<script src="{base}assets/math-config.js"></script><script defer src="{base}assets/mathjax.js"></script>' if math else ''
    can=f'<link rel="canonical" href="{E(canonical)}">' if canonical else ''
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{E(title)} | {E(P["name"])}</title>{can}<link rel="stylesheet" href="{base}assets/style.css?v={STYLE_VERSION}"><link rel="alternate" type="application/rss+xml" href="{base}feed.xml" title="Research notes">{mj}</head><body class="page-{E(active.lower())}"><a class="skip" href="#main">Skip to content</a><header class="mast"><div class="mast-inner"><a class="brand" href="{base}index.html">{E(P["name"])}</a><nav aria-label="Main navigation">{menu}</nav></div></header><div class="shell">{sidebar}<main id="main" class="content">{body}</main></div><footer>© {date.today().year} {E(P["name"])} · <a href="{base}feed.xml">RSS</a></footer><script src="{base}assets/site.js"></script></body></html>'

def safe_unzip(z,dest):
    with zipfile.ZipFile(z) as f:
        if sum(i.file_size for i in f.infolist())>100_000_000: raise ValueError('ZIP too large')
        for i in f.infolist():
            p=(dest/i.filename).resolve()
            if not p.is_relative_to(dest.resolve()) or (i.external_attr >> 16) & 0o170000 == 0o120000: raise ValueError('Unsafe ZIP path')
        f.extractall(dest)

def post_sources():
    for folder in sorted((ROOT/'posts').iterdir()):
        if folder.is_dir() and (folder/'post.json').exists():
            meta=J(folder/'post.json')
            if meta == []: continue  # Empty metadata disables a post.
            if not isinstance(meta,dict): raise ValueError(f'{folder}/post.json: expected an object or [] to disable')
            yield slug(folder.name),meta,folder
    for z in sorted((ROOT/'posts/uploads').glob('*.zip')):
        meta=z.with_suffix('.json')
        if not meta.exists(): raise ValueError(f'Add {meta.name} beside {z.name}')
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);safe_unzip(z,d);m=J(meta)
            if not (d/m.get('source','main.tex')).exists():
                children=[p for p in d.iterdir() if p.is_dir() and p.name!='__MACOSX'];
                if len(children)==1:d=children[0]
            yield slug(z.stem),m,d

def convert(slug_,m,folder):
    source=(folder/m.get('source','main.tex')).resolve()
    if not source.is_relative_to(folder.resolve()) or not source.is_file(): raise ValueError(f'{slug_}: source missing')
    # Constrain source includes and reject TeX execution features / unsupported graphics.
    for f in folder.rglob('*.tex'):
        t=re.sub(r'(?<!\\)%[^\n]*','',f.read_text())
        if re.search(r'\\(?:write18|openin|openout|read|input\s*\||include\s*\||directlua|usepackage\s*\{(?:minted|tikz|pstricks)\})',t): raise ValueError(f'{f.name}: unsupported or unsafe TeX')
        for target in re.findall(r'\\(?:input|include|includegraphics|bibliography)(?:\[[^\]]*\])*\s*\{([^}]+)\}',t):
            for v in target.split(','):
                if not (f.parent/v.strip()).resolve().is_relative_to(folder.resolve()):raise ValueError(f'{f.name}: path outside source folder')
    bibs=list(folder.rglob('*.bib')); args=['pandoc',str(source),'-f','latex+raw_tex','-t','json','--fail-if-warnings']
    ast=json.loads(run(*args,cwd=source.parent))
    def walk(obj):
        if isinstance(obj,dict) and obj.get("t")=="Cite":return
        if isinstance(obj,dict):
            if obj.get('t') in ('RawInline','RawBlock') and obj['c'][0] in ('tex','latex') and obj['c'][1] != r"\centering" and not re.fullmatch(r"\\(?:label|ref|eqref|pageref|bibliographystyle|bibliography)\{[^}]+\}",obj['c'][1]): raise ValueError(f'{slug_}: unsupported LaTeX: {obj["c"][1][:180]}')
            if obj.get('t')=='CodeBlock' and not obj['c'][0][1] and obj['c'][1].lstrip().startswith(('from ','import ','def ')):obj['c'][0][1]=['python']
            for v in obj.values():walk(v)
        elif isinstance(obj,list):
            for v in obj:walk(v)
    walk(ast)
    ast=json.loads(run("pandoc",str(source),"-f","latex","-t","json","--fail-if-warnings",cwd=source.parent))
    walk(ast)
    args=['pandoc','-f','json','-t','html','--mathjax','--wrap=none','--fail-if-warnings','--shift-heading-level-by=1']
    if bibs:args+=['--citeproc','--metadata=link-citations:true']+[f'--bibliography={p}' for p in bibs]
    raw=run(*args,cwd=source.parent,stdin=json.dumps(ast)); soup=BeautifulSoup(raw,'html.parser')
    for tag in soup.select('div.proof'):
        tag.name='details';s=soup.new_tag('summary');s.string='Proof';tag.insert(0,s)
    eqs={};
    for math in soup.select('.math.display'):
        labels=re.findall(r'\\label\{([^}]+)\}',math.get_text())
        for label in labels:
            if label in eqs:raise ValueError(f'Duplicate equation label {label}')
            eqs[label]=len(eqs)+1
        if labels and len(labels)==1 and not re.search(r'\\begin\{(?:align|gather|multline)',math.get_text()):
            label=labels[0]; math['id']=label; txt=math.get_text().replace(r'\label{'+label+'}','');math.string=txt.replace(r'\]',r'\tag{'+str(eqs[label])+r'}\]')
        elif labels:
            for label in labels:
                a=soup.new_tag('span',id=label);math.insert_before(a)
    for a in soup.select('a[data-reference]'):
        target=a['data-reference']
        if target in eqs:a.string=f'({eqs[target]})' if a.get('data-reference-type')=='eqref' else str(eqs[target])
        elif not soup.find(id=target):raise ValueError(f'{slug_}: unresolved reference {target}')
    for tag in soup.select('img[src],embed[src]'):
        src=tag['src']; p=(source.parent/src).resolve()
        if not p.is_relative_to(folder.resolve()) or not p.is_file():raise ValueError(f'{slug_}: missing/unsafe figure {src}')
        ext=p.suffix.lower(); rel=Path('figures')/p.relative_to(folder.resolve()); dest=OUT/'posts'/slug_/rel;dest.parent.mkdir(parents=True,exist_ok=True)
        if ext=='.pdf':
            info=run('pdfinfo',str(p)); pages=re.search(r'^Pages:\s+(\d+)',info,re.M)
            if not pages or pages.group(1)!='1':raise ValueError(f'{p.name}: PDF figure must have one page')
            dest=dest.with_suffix('.svg'); rel=rel.with_suffix('.svg');run('pdftocairo','-svg',str(p),str(dest))
        elif ext in ('.svg','.png','.jpg','.jpeg','.webp','.gif'):shutil.copy2(p,dest)
        else:raise ValueError(f'Unsupported figure format {ext}')
        tag.name='img';tag.attrs={'src':quote(rel.as_posix()),'alt':tag.get('alt') or (tag.parent.figcaption.get_text() if tag.parent.name=='figure' and tag.parent.figcaption else p.stem)}
    # Ensure DOI/arXiv links are clickable in the generated reference list.
    for b in bibs:
        for rec in json.loads(run('pandoc','-f','biblatex','-t','csljson',str(b))):
            entry=soup.find(id='ref-'+rec['id'])
            if entry:
                for key,url in [('DOI','https://doi.org/'+rec.get('DOI','')),('URL',rec.get('URL',''))]:
                    if rec.get(key) and urlsplit(url).scheme in ('https','http') and not entry.find('a',href=url):
                        a=soup.new_tag('a',href=url);a.string='DOI' if key=='DOI' else ('arXiv' if 'arxiv.org' in url else 'Link');entry.append(' · ');entry.append(a)
    if soup.select_one('#refs'):
        h=soup.new_tag('h2',id='references');h.string='References';soup.select_one('#refs').insert_before(h)
    toc=''.join(f'<a href="#{E(h["id"])}">{E(h.get_text())}</a>' for h in soup.select('h2[id],h3[id]'))
    # Portable Markdown export for external platforms; manual preview required.
    portable=BeautifulSoup(str(soup),'html.parser'); math_tokens={}
    for el in portable.select('.math'):
        token='MATHPLACEHOLDER'+str(len(math_tokens))+'END'; txt=el.get_text()
        if txt.startswith(r'\('): txt='$'+txt[2:-2]+'$'
        elif txt.startswith(r'\['): txt='\n\n$$\n'+txt[2:-2]+'\n$$\n\n'
        math_tokens[token]=txt;el.replace_with(token)
    for el in portable.select('#refs, .csl-entry'):
        el.name='p' if 'csl-entry' in el.get('class',[]) else 'section';el.attrs={}
    for el in portable.select('a[href^="#"]'):
        el.unwrap()
    for el in portable.select('details'):
        el.name='div';el.attrs={}
    export=run('pandoc','-f','html','-t','gfm','--wrap=none',stdin=str(portable))
    for token,txt in math_tokens.items():export=export.replace(token,txt)
    write(Path('posts')/slug_/'crosspost.md',export)
    note='<p class="note">Sample article — not a published research post. Remove the example folder when ready.</p>' if m.get('sample') else ''
    discussion=''.join('<p>'+link(m[k],label)+'</p>' for k,label in [('original_url','Original article'),('discussion_url','External discussion')] if m.get(k))
    article_eyebrow=f'<div class="eyebrow">{E(heading("article"))}</div>' if heading('article') else ''
    body=f'<div class="article-grid"><article>{article_eyebrow}<h1>{E(m["title"])}</h1><p class="meta">{E(m["date"])} · {E(" · ".join(m.get("categories",[])))}</p>{note}{discussion}{soup}<p class="meta"><a href="crosspost.md">Portable article export</a></p></article><aside class="toc"><strong>{E(heading("toc"))}</strong>{toc}{discussion}</aside></div>'
    path=f'posts/{slug_}/index.html';write(path,layout(m['title'],body,'Blog',2,m.get('original_url') or (SITE+'/'+path if SITE else None),True));return path

def post_card(m):
    url=m['path']; title=E(m['title']); label=' <span class="sample">Sample</span>' if m.get('sample') else ''
    badge=f'<p class="meta">{E(m.get("platform",""))} · {"External article" if m.get("external") else "Cross-posted"}</p>' if m.get('platform') else ''
    cat='|'.join(m.get('categories',[])); discussion=' · '+link(m['discussion_url'],'Discussion') if m.get('discussion_url') else ''
    return f'<article class="post" data-item data-category="{E(cat)}"><h3><a href="{E(url)}">{title}</a>{label}</h3><div class="meta">{E(m["date"])} · {E(cat.replace("|"," · "))}</div><p>{E(m.get("excerpt",""))}</p>{badge}<a href="{E(url)}">{"Read on original platform ↗" if m.get("external") else "Read article →"}</a>{discussion}</article>'
def select(label,key,values):return f'<label><span class="meta">{label} </span><select data-filter="{key}"><option value="">All</option>'+''.join(f'<option value="{E(v)}">{E(v)}</option>' for v in sorted(set(values),reverse=key=='year'))+'</select></label>'
def controls(choices):return '<div class="controls"><input id="search" type="search" aria-label="Search" placeholder="Search…">'+''.join(select(*c) for c in choices)+'</div><p id="status" class="meta" aria-live="polite"></p>'
def bib_html(value):
    """Render only safe inline formatting from Pandoc's CSL JSON."""
    soup=BeautifulSoup(str(value),'html.parser')
    allowed={'b','strong','i','em','sup','sub','u','s','small','sc'}
    for tag in list(soup.find_all(True)):
        if tag.name in ('script','style','iframe','object'):
            tag.decompose()
        elif tag.name not in allowed:
            tag.unwrap()
        else:
            tag.attrs={}
    return str(soup)
def publications():
    bib=ROOT/'content/papers.bib'; records=json.loads(run('pandoc','-f','biblatex','-t','csljson',str(bib))); groups=defaultdict(list); types=[]; areas=[]
    for i,r in enumerate(records):
        year=str(r.get('issued',{}).get('date-parts',[['Undated']])[0][0]);typ={'article-journal':'Journal','paper-conference':'Conference','article':'Preprint'}.get(r.get('type'),'Other');types.append(typ)
        keywords=r.get('keyword','');tags=[s.strip() for s in re.split('[,;]',keywords) if s.strip()] if isinstance(keywords,str) else keywords;areas+=tags
        authors=', '.join(a.get('literal') or ' '.join(filter(None,[a.get('given'),a.get('dropping-particle'),a.get('non-dropping-particle'),a.get('family'),a.get('suffix')])) for a in r.get('author',[]));venue=r.get('container-title') or r.get('publisher') or '';ls=[]
        if r.get('DOI'):ls.append(link('https://doi.org/'+r['DOI'],'DOI'))
        if r.get('URL'):ls.append(link(r['URL'],'Book' if r.get('type')=='book' else 'Thesis' if r.get('type')=='thesis' else 'arXiv' if 'arxiv.org' in r['URL'] else 'Paper'))
        if r.get('abstract'):ls.append(f'<details><summary>Abstract</summary><p>{bib_html(r["abstract"])}</p></details>')
        bibtext=run('pandoc','-f','csljson','-t','biblatex',stdin=json.dumps([r]));ls.append(f'<button type="button" data-copy="bib-{i}">Copy BibTeX</button><pre hidden id="bib-{i}">{E(bibtext)}</pre>')
        groups[year].append(f'<article class="publication" data-item data-year="{E(year)}" data-type="{E(typ)}" data-area="{E("|".join(tags))}"><h3>{bib_html(r.get("title","Untitled"))}</h3><p>{E(authors)}</p><p class="meta">{bib_html(venue)} · {E(year)} · {E(typ)}</p>{" · ".join(ls)}</article>')
    body=htag(1,heading('publications'))+controls([('Year','year',list(groups)),('Type','type',types),('Area','area',areas)])+''.join(f'<section data-group><h2>{E(y)}</h2>{"".join(groups[y])}</section>' for y in sorted(groups,reverse=True))
    if not records:body+='<p class="note">Publication list to be added. No sample publications are presented as real research.</p>'
    write('publications.html',layout('Publications',body,'Publications'))
def build():
    if OUT.exists():shutil.rmtree(OUT)
    OUT.mkdir();shutil.copytree(ROOT/'assets',OUT/'assets');write('.nojekyll','');posts=[];seen=set()
    for s,m,folder in post_sources():
        date.fromisoformat(m['date']);m['path']=convert(s,m,folder);posts.append(m)
        seen.update(m[k].rstrip('/') for k in ('original_url','discussion_url') if m.get(k))
    for m in J(ROOT/'content/external-posts.json'):
        date.fromisoformat(m['date']);url=m['url'];link(url,'validate');keys={url.rstrip('/')}|{v.rstrip('/') for v in m.get('aliases',[])}
        if seen&keys:continue
        seen|=keys;m.update(path=url,external=True);posts.append(m)
    posts.sort(key=lambda m:m['date'],reverse=True)
    body=htag(1,heading('home'))+f'<p>{E(P["bio"])}</p>'+render_sections(P.get('home_sections',[]),posts)
    write('index.html',layout('Home',body,'Home'))
    write('blog.html',layout('Blog',htag(1,heading('blog'))+(f'<p>{E(P.get("blog_tagline", ""))}</p>' if P.get('blog_tagline') else '')+controls([('Category','category',[c for m in posts for c in m.get('categories',[])])])+''.join(post_card(m) for m in posts),'Blog'))
    publications()
    write('cv.html',layout('Curriculum vitae',htag(1,heading('cv'))+render_sections(P.get('cv_sections',[])),'CV'))
    for key in ('teaching','projects','talks'):
        sections=P.get(key+'_sections',[{'entries':P.get(key,[])}])
        if key!='teaching' and not P.get(key) and not P.get(key+'_sections'):continue
        write(key+'.html',layout(key.title(),htag(1,heading(key))+render_sections(sections),key.title()))
    items=''.join(f'<item><title>{xml(m["title"])}</title><link>{xml(m["path"] if m.get("external") else SITE+"/"+m["path"])}</link><guid>{xml(m["path"] if m.get("external") else SITE+"/"+m["path"])}</guid><description>{xml(m.get("excerpt",""))}</description><pubDate>{date.fromisoformat(m["date"]).strftime("%a, %d %b %Y 00:00:00 GMT")}</pubDate></item>' for m in posts if not m.get('sample'))
    write('feed.xml',f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{xml(P["name"])} — Research notes</title><link>{xml(SITE or "./")}</link><description>{xml(P.get("blog_tagline") or "")}</description>{items}</channel></rss>')
    if SITE:write('sitemap.xml','<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+''.join(f'<url><loc>{xml(SITE+"/"+p.relative_to(OUT).as_posix())}</loc></url>' for p in OUT.rglob('*.html'))+'</urlset>')
    print(f'Built {len(list(OUT.rglob("*.html")))} pages, {len(posts)} posts in {OUT}')
if __name__=='__main__':build()
