"""Make a deterministic chalk-grain derivative of Finger Paint (SIL OFL)."""
import math
import random
import sys
from fontTools.ttLib import TTFont
from fontTools.pens.pointInsidePen import PointInsidePen
from fontTools.pens.recordingPen import RecordingPen


def make(source, destination):
    font = TTFont(source)
    glyf = font['glyf']
    glyphset = font.getGlyphSet()
    scale = font['head'].unitsPerEm / 1000
    cmap = font.getBestCmap()
    names = {name for cp, name in cmap.items() if chr(cp).isalnum() and cp < 0x250}
    total = 0
    for name in sorted(names):
        g = glyf[name]
        if g.isComposite() or g.numberOfContours <= 0:
            continue
        original = RecordingPen()
        g.draw(original, glyf)
        pen = PointInsidePen(glyphset, (0, 0))
        def winding(x, y):
            pen.setTestPoint((x, y))
            original.replay(pen)
            return pen.getWinding()
        rng = random.Random('Academic Chalk v1:' + name)
        holes = []
        target = max(2, min(18, int((g.xMax-g.xMin)*(g.yMax-g.yMin)/(23000*scale**2))))
        for _ in range(target * 14):
            if len(holes) >= target:
                break
            x = rng.uniform(g.xMin, g.xMax)
            y = rng.uniform(g.yMin, g.yMax)
            r = rng.uniform(10, 21)*scale
            w = winding(x, y)
            if abs(w) != 1 or any(math.hypot(x-a,y-b) < r+t+3*scale for a,b,t in holes):
                continue
            if any(winding(x+1.3*r*math.cos(k*math.tau/8), y+1.3*r*math.sin(k*math.tau/8)) != w for k in range(8)):
                continue
            points = []
            for k in range(7):
                theta = -w*k*math.tau/7
                rad = r*rng.uniform(.65,1.0)
                points.append((round(x+rad*math.cos(theta)),round(y+rad*math.sin(theta))))
            if len(set(points)) != len(points):
                continue
            g.coordinates.extend(points)
            g.flags.extend([1]*len(points))
            g.endPtsOfContours.append(len(g.coordinates)-1)
            g.numberOfContours += 1
            holes.append((x,y,r))
            total += 1
    glyf.removeHinting()
    for key in ('DSIG','hdmx','LTSH','VDMX'):
        if key in font:
            del font[key]
    family = 'Academic Chalk'
    replacements = {1:family,2:'Regular',3:'AcademicChalk-Regular-1.0',4:family+' Regular',6:'AcademicChalk-Regular',16:family,17:'Regular',18:family+' Regular',21:family,22:'Regular',25:'AcademicChalk'}
    for record in list(font['name'].names):
        if record.nameID in replacements:
            font['name'].setName(replacements[record.nameID],record.nameID,record.platformID,record.platEncID,record.langID)
    font['head'].fontRevision = 1.0
    font.flavor = 'woff'
    font.save(destination)
    check = TTFont(destination)
    assert check.getBestCmap() == cmap and total > 0
    print(f'Academic Chalk: {total} grain contours; {len(cmap)} mapped characters')


if __name__ == '__main__':
    make(*sys.argv[1:])
