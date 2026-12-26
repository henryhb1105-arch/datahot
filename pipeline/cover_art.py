"""Original DataHot prints and radio dial. One SVG definition per design per page."""
from math import pi, sin


def _gradient(name, colors, x=0, y=1):
    colors = colors.split()
    stops = ''.join(f'<stop offset="{i / (len(colors)-1):.3f}" stop-color="#{c}"/>'
                    for i, c in enumerate(colors))
    return f'<linearGradient id="{name}" x2="{x}" y2="{y}">{stops}</linearGradient>'


def _paper(fill):
    return f'<rect width="100" height="100" fill="{fill}"/>'


def _business():
    rings = ''.join(f'<circle r="{101-i*5.1:.1f}"/>' for i in range(14))
    bars, shadows = [], []
    for i in range(7):
        x, y = i*16-6, 62-i*9
        bars.append(f'<path fill="#0eaa62" d="M{x} {y}l16 -8 13 8 -16 8z"/>'
                    f'<path fill="#0d4932" d="M{x} {y}l13 8v95h-13Z"/>'
                    f'<path fill="#013830" d="M{x+13} {y+8}l16 -8v100h-16z"/>')
        shadows.append(f'M{x+13} {y+8}l16 -8v95h-16z')
    lines = ''.join(f'M-4 {77+4*i}l108 -60' for i in range(12))
    return (_paper('#c5ec50') +
            f'<g fill="none" stroke="#edfbb2" stroke-width="1.1" transform="translate(93 100)">{rings}</g>'
            '<circle cx="23" cy="24" r="11" fill="#fbffe2"/>' + ''.join(bars) +
            f'<path stroke="#6fe879" stroke-width="1.3" d="{lines}"/>'
            f'<path fill="#012f21" opacity=".5" d="{"".join(shadows)}"/>')


def _technology():
    lines = ''.join(f'M{i*8-58} 102l105 -105' for i in range(14))
    discs = []
    for i in range(14):
        radius = 35-13*sin(pi*i/13)
        discs.append(f'<ellipse cx="50" cy="{83-5.1*i:.1f}" rx="{radius:.2f}" ry="{radius*.405:.2f}"/>')
    return (_gradient('disc', 'e0fff1 89f8ce 1acda4 056464', 1, .2) +
            _gradient('cloud', '002f36 04695c', 1, .8) + _paper('url(#cloud)') +
            f'<path d="{lines}" stroke="#91f8e7" stroke-opacity=".14"/>'
            '<g transform="rotate(32 50 50)"><g fill="url(#disc)" stroke="#064e47" stroke-width="1.3">' +
            ''.join(discs) + '</g><ellipse cx="50" cy="16.7" rx="13.8" ry="5.6" fill="#00443e"/></g>')


def _ribbons():
    # Offset S-curves stay legible in the square thumbnail and wide player crop.
    bands = ''.join(f'<path d="M-8 {y}C25 {y+26} 33 {y+32} 50 50S80 {70-y} 108 {100-y}"/>'
                    for y in range(4, 78, 4))
    return (_gradient('ribbon', 'ccff83 52e3ae 059376 78ebc3 e8ffae', 1, .15) +
            _gradient('slope', '023b3b 006f56', 1, 1) + _paper('url(#slope)') +
            f'<g fill="none" stroke="url(#ribbon)" stroke-width="2.3" transform="rotate(-22 50 50)">{bands}</g>')


def _industry():
    rays = ''.join(f'M-5 {18+i*3.1:.1f}h110' for i in range(16))
    hills = ''.join(f'<path d="M-10 {y}c37 -44 56 3 81 -34q17 -25 39 -15V145H-10Z"/>'
                    for y in range(86, 137, 3))
    return (_paper('#f4d781') + '<circle cx="63" cy="38" r="26" fill="#fcf9ce"/>'
            f'<path d="{rays}" stroke="#fff5b6" stroke-width=".9"/>'
            '<path d="M-3 36Q27 24 48 64L90 100H-3Z" fill="#91ae56"/>'
            '<path d="M0 49Q30 36 54 78L79 100H0Z" fill="#539860"/>'
            f'<g fill="#054b39" stroke="#c1e97b" stroke-width="1.25">{hills}</g>')


def _agents():
    layers = []
    for i in range(11):
        r = 38-1.7*i
        layers.append(f'<rect x="{30+4*i-r*.58:.2f}" y="{50-r:.1f}" width="{r*1.16:.2f}" '
                      f'height="{r*2:.1f}" rx="{r*.58:.2f}"/>')
    return (_gradient('mesh', 'e5f9c7 80e1c0 4ac5b1', 1, 1) + _paper('url(#mesh)') +
            '<pattern id="dots" width="8" height="10" patternUnits="userSpaceOnUse">'
            '<circle cx="4" cy="6" r=".7" fill="#429474"/></pattern>' + _paper('url(#dots)') +
            '<g transform="rotate(-30 50 50)"><g stroke="#a9fcdc" stroke-width="1.5" fill="#003f39">' +
            ''.join(layers) + '</g><ellipse cx="70" cy="50" rx="6" ry="11" fill="#cdff83"/></g>')


def _dial():
    # The transport state glyph is drawn separately so play and pause share a face.
    ticks = []
    for i in range(61):
        major = i % 5 == 0
        length = 77 if i == 23 else 73 if major else 67
        width = 3.8 if i == 23 else 2.2 if major else 1.3
        color = '#d2ff56' if i <= 23 else '#d5e9d7' if major else '#8eb4a1'
        ticks.append(f'<path transform="rotate({i*5-150})" d="M0 -58V-{length}" stroke="{color}" stroke-width="{width}"/>')
    wave = ''.join(f'M{4*i-12} -{y}v{y*2}' for i, y in enumerate([2,5,8,3,6,4,2]))
    return (
        _gradient('housing', '427154 184532 073326 001b13', .3) +
        _gradient('rim', '568965 1f553a 36724c 477c50 0b2e20', .25) +
        _gradient('edge', 'f7ffaf c7f94d 89bf27 73ae20', .05) +
        _gradient('face', 'ebff83 d4fa49 b4ec32', .45) +
        '<radialGradient id="dial-shadow"><stop offset=".6" stop-color="#00160e" stop-opacity=".87"/>'
        '<stop offset="1" stop-color="#00160e" stop-opacity="0"/></radialGradient>'
        '<g id="radio-dial" stroke-linecap="round">'
        '<circle cy="3" r="67" fill="url(#dial-shadow)"/>' + ''.join(ticks) +
        '<circle cy="1" r="54" fill="url(#housing)"/><circle r="52" fill="#002217"/>'
        '<circle r="50" fill="url(#rim)"/><circle r="49" fill="url(#housing)"/>'
        '<circle r="46.6" stroke="#062719" stroke-opacity=".68" stroke-width="3.7" stroke-linecap="butt" '
        'stroke-dasharray="1 1.615" fill="none"/><circle cy="1" r="45" fill="#021f15"/>'
        '<circle r="43" fill="url(#edge)"/><circle cy="-2" r="40.5" fill="url(#face)"/>'
        '<path d="M-41 -2a41 41 0 0 1 82 0" fill="none" stroke="#f6ffba" stroke-width=".95"/>'
        f'<path transform="translate(0 65)" stroke="#cbf967" stroke-width="2" d="{wave}"/></g>'
    )


def listening_art():
    prints = [('business', _business), ('technology', _technology), ('industry', _industry),
              ('agents', _agents), ('ribbons', _ribbons)]
    groups = ''.join(f'<g id="art-{name}">{draw()}</g>' for name, draw in prints)
    return f'<svg width="0" height="0" aria-hidden="true" style="position:absolute"><defs>{groups}{_dial()}</defs></svg>'


def reading_art(*, recommended=False):
    design = _industry() if recommended else _business()
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">{design}</svg>'
