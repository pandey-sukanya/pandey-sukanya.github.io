"""Make a deterministic chalk-grain derivative of Finger Paint (SIL OFL)."""
# Standard-library modules for geometry, reproducible random sampling,
# and reading command-line arguments.
import math
import random
import sys
# FontTools reads/writes font files and provides geometric tests on glyph outlines.
from fontTools.ttLib import TTFont
from fontTools.pens.pointInsidePen import PointInsidePen
from fontTools.pens.recordingPen import RecordingPen


def make(source, destination):
    # 1. Load the original typeface. A glyph is the outline used to draw a
    # character; a contour is a closed boundary of that outline.
    font = TTFont(source)
    glyf = font['glyf']
    glyphset = font.getGlyphSet()
    # Express geometric distances relative to a 1000-unit em square so that
    # the grain size scales with the font's internal coordinate system.
    scale = font['head'].unitsPerEm / 1000
    # The character map associates Unicode code points with glyph names.
    # Several characters can share a glyph, so use a set of names.
    cmap = font.getBestCmap()
    # Modify letters and numbers in the Unicode range below U+0250.
    # Leave punctuation and other characters in their original form.
    names = {name for cp, name in cmap.items() if chr(cp).isalnum() and cp < 0x250}
    total = 0
    # 2. Process each selected glyph independently.
    for name in sorted(names):
        g = glyf[name]
        # Skip empty outlines and composite glyphs (those built from other
        # glyphs). Composite characters can inherit changes to their components.
        if g.isComposite() or g.numberOfContours <= 0:
            continue
        # Record the unmodified outline once. All inside/outside tests below
        # refer to this original geometry, not to the newly added holes.
        original = RecordingPen()
        g.draw(original, glyf)
        pen = PointInsidePen(glyphset, (0, 0))
        # The winding number counts signed turns of the outline around a
        # point. Under the nonzero winding fill rule, zero means unfilled;
        # +1 or -1 means filled with a single net orientation.
        def winding(x, y):
            pen.setTestPoint((x, y))
            original.replay(pen)
            return pen.getWinding()
        # 3. Choose candidate locations for missing chalk particles.
        # A seed based on the glyph name makes the texture reproducible.
        rng = random.Random('Academic Chalk v1:' + name)
        holes = []
        # Use the bounding-box area as a proxy for glyph size. Aim for
        # between 8 and 42 holes; the constants are aesthetic parameters,
        # not mathematical guarantees about how many holes will fit.
        target = max(8, min(42, int((g.xMax-g.xMin)*(g.yMax-g.yMin)/(9000*scale**2))))
        # Limit the number of sampling attempts so thin glyphs do not cause
        # an unbounded search. A glyph may end up with fewer than target holes.
        for _ in range(target * 24):
            if len(holes) >= target:
                break
            # Sample a centre uniformly from the bounding box and a nominal
            # hole radius between 4.5 and 8.5 units per 1000-unit em.
            x = rng.uniform(g.xMin, g.xMax)
            y = rng.uniform(g.yMin, g.yMax)
            r = rng.uniform(4.5, 8.5)*scale
            # Reject centres outside the ink or with multiple net winding.
            # Also reject centres too close to a previously accepted hole.
            w = winding(x, y)
            if abs(w) != 1 or any(math.hypot(x-a,y-b) < r+t+1.2*scale for a,b,t in holes):
                continue
            # Test eight points on a circle slightly larger than the hole.
            # All must have the same winding number as the centre. This is
            # a sampled clearance test, not a proof of full containment.
            if any(winding(x+1.3*r*math.cos(k*math.tau/8), y+1.3*r*math.sin(k*math.tau/8)) != w for k in range(8)):
                continue
            # 4. Construct an irregular seven-sided polygon. Randomise the
            # radial distance of each vertex to mimic a chipped chalk stroke.
            points = []
            for k in range(7):
                # Orient the polygon opposite to the original winding so its
                # interior cancels the ink under the nonzero winding rule.
                theta = -w*k*math.tau/7
                rad = r*rng.uniform(.65,1.0)
                points.append((round(x+rad*math.cos(theta)),round(y+rad*math.sin(theta))))
            # Reject polygons with repeated vertices after rounding.
            if len(set(points)) != len(points):
                continue
            # Append the polygon as a new closed TrueType contour. Flag 1
            # marks each vertex as an on-curve point (straight edges).
            # The endpoint index marks where the new contour ends.
            g.coordinates.extend(points)
            g.flags.extend([1]*len(points))
            g.endPtsOfContours.append(len(g.coordinates)-1)
            g.numberOfContours += 1
            # Remember the centre and radius for subsequent separation tests.
            holes.append((x,y,r))
            total += 1
    # 5. Remove old grid-fitting instructions and tables that may no longer
    # match the modified outlines. Preserve character mappings and metrics.
    glyf.removeHinting()
    for key in ('DSIG','hdmx','LTSH','VDMX'):
        if key in font:
            del font[key]
    # 6. Give the derivative its own family and style identifiers. Keep the
    # original copyright and licence records rather than renaming the source.
    family = 'Academic Chalk'
    # TrueType name IDs identify family, subfamily, unique ID, full name,
    # PostScript name and optional typographic/compatible family names.
    replacements = {1:family,2:'Regular',3:'AcademicChalk-Regular-2.0',4:family+' Regular',6:'AcademicChalk-Regular',16:family,17:'Regular',18:family+' Regular',21:family,22:'Regular',25:'AcademicChalk'}
    for record in list(font['name'].names):
        if record.nameID in replacements:
            font['name'].setName(replacements[record.nameID],record.nameID,record.platformID,record.platEncID,record.langID)
    # 7. Export a compressed Web Open Font Format (WOFF) file for browsers.
    font['head'].fontRevision = 2.0
    font.flavor = 'woff'
    font.save(destination)
    # Reopen the output to check that it is readable, retains the original
    # Unicode character map, and contains at least one newly added hole.
    # This is a structural check, not a visual test of every glyph.
    check = TTFont(destination)
    assert check.getBestCmap() == cmap and total > 0
    print(f'Academic Chalk: {total} grain contours; {len(cmap)} mapped characters')


# Command line: python scripts/make_academic_chalk.py INPUT.ttf OUTPUT.woff
if __name__ == '__main__':
    make(*sys.argv[1:])
