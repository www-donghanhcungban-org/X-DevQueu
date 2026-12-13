"""Chuyển động theo thời gian thực. Tọa độ tâm tính theo ảnh, kích thước theo chiều cao."""

from math import atan2, cos, sin, tau
from typing import NamedTuple

GULL, EAGLE, MONARCH, MORPHO, DOLPHIN, TROUT, HARE = range(7)
PARTS = (10, 10, 10, 10, 11, 11, 18, 8, 8, 14, 10)

# Loài, cao độ, số con. Các cá thể xa bay chậm hơn trong mặt phẳng ảnh.
WINGS = {
    "moraine": (EAGLE, .30, 4), "borealis": (EAGLE, .55, 3), "breaker": (GULL, .24, 4), "lagoon": (GULL, .23, 6),
    "frost": (EAGLE, .31, 3), "boathouse": (GULL, .41, 3), "highlands": (EAGLE, .27, 5),
    "turquoise": (GULL, .32, 5), "camp": (EAGLE, .27, 3), "summit": (EAGLE, .21, 4),
    "mists": (EAGLE, .33, 5), "autumn": (EAGLE, .24, 2), "mesa": (EAGLE, .22, 4),
    "violet": (GULL, .27, 5), "hills": (EAGLE, .35, 5), "dew": (EAGLE, .22, 5),
    "valley": (EAGLE, .29, 3), "cove": (EAGLE, .41, 4), "ember": (EAGLE, .27, 6),
}
GARDENS = {
    "woodland": (MORPHO, .67), "lavender": (MONARCH, .63), "sakura": (MORPHO, .47),
    "bamboo": (MORPHO, .56), "prairie": (MONARCH, .64), "creek": (MORPHO, .59),
    "valley": (MONARCH, .80), "dew": (MONARCH, .64),
}
# Loài, mặt nước, tâm, độ cao, tầm xa, thời gian bật và chu kỳ.
LEAPS = {
    "lagoon": (DOLPHIN, .552, .694, .093, .155, 1.63, 18.),
    "moraine": (TROUT, .79, .44, .054, .099, .94, 13.),
    "turquoise": (TROUT, .765, .70, .065, .10, 1.05, 14.),
    "boathouse": (TROUT, .88, .28, .045, .077, .91, 14.),
    "creek": (TROUT, .86, .55, .041, .074, .86, 17.),
}
FIELDS = {"prairie": .74, "valley": .891, "dew": .808, "hills": .855}


class Pose(NamedTuple):
    kind: int
    x: float
    y: float
    size: float
    yaw: float
    pitch: float
    roll: float
    phase: float
    flex: float
    ground: float = 2.
    opacity: float = 1.


def jump(name, seconds, delay=0.):
    species, water, center, rise, reach, duration, period = LEAPS[name]
    local = (seconds + .5*duration - delay) % period
    u = (local-period if local > period-.32*duration else local)/duration
    size = .092 if species == DOLPHIN else .039
    if delay:
        center -= .115
        rise *= .74
        size *= .76
    x = center+reach*(u-.5)
    y = water-4*rise*u*(1-u)
    pitch = atan2(4*rise*(1-2*u), reach*1.60)
    return Pose(species, x, y, size, -.13, pitch, -.14, u*tau, u, water)


# Phân đàn theo tầng nước, chừa khoảng cho chủ thể chính.
TANG, RAY, JELLY, TURTLE = 7, 8, 9, 10
SEA = {
    "abyss": (RAY, .48, 14), "reef": (TANG, .35, 6), "turtle": (TANG, .83, 7),
    "shoal": (TANG, .20, 7), "shark": (TANG, .17, 9), "clown": (TANG, .84, 4),
    "goldfish": (JELLY, .76, 3), "tang": (JELLY, .24, 4),
}


def underwater(name, t, strip):
    kind, level, group = SEA[name]
    if name in ("reef", "shoal"):
        a = .37*t
        u = (t/46.+.36) % 1.
        y = .49 if strip else .566+.104*cos(a*.54)
        yield Pose(TURTLE, 1.34*u-.17, y, .73 if strip else .187, .46*sin(a), .11*cos(a),
                   -.55+.14*sin(a*.8), 2.05*t, .7)
    if kind == RAY:
        for i in range(2):
            a = .43*t+i*1.34
            u = (.31-i*.24+t/(32.+i))%1.
            y = .5 if strip else level+.079*sin(a)-i*.095
            yield Pose(RAY, u*1.51-.255, y, .62 if strip else (.22-i*.077), .62*sin(a),
                       .105*cos(a), -.44+.18*sin(a*.54), t*2.17+i, .67, opacity=.92-.18*i)
    if kind == JELLY or name == "abyss":
        for i in range(5):
            phase = 2.87*t+i*2.31
            x = .15+.185*i+.055*cos(.33*t+i)
            y = 1.18-1.49*((.071+i*.227+t/(47.+i*2))%1.)+.009*sin(phase)
            yield Pose(JELLY, x, y, .64 if strip else .106-.013*(i%3),
                       0., .2*sin(t*.3+i), .07, phase, i%2, opacity=.60)
    for i in range(group):
        school = (t/21.+.24+.032*i) % 1.
        phase = t*(7.4+i*.092)+i*1.61
        x = 1.35*school-.16+.016*sin(.73*t+i)
        y = level+.063*sin(.44*t+i*1.12)+.03*cos(.67*t+i*.37)
        size = .035+.024*(.5+.5*sin(i*14.1))
        if strip:
            y, size = .53+.22*sin(.51*t+i), size*6.
        yield Pose(TANG, x, y, size, .27*sin(.64*t+i), .13*cos(.88*t+i), .11, phase, i%3, opacity=.87)


def actors(name, seconds, strip=False):
    """Quỹ đạo liên tục, không phụ thuộc số khung hình hay tốc độ luồng vẽ."""
    if name in SEA:
        yield from underwater(name, seconds, strip)
    if name in WINGS:
        species, level, count = WINGS[name]
        for i in range(count):
            distance = (i % 3)*.19 + (i//3)*.08
            duration = (19. if species == GULL else 24.)*(1.+distance*.14)
            # Lượn theo luồng gió, vỗ cánh thành đợt. Tốc độ và cao độ trôi
            # theo thời gian, không lặp nguyên đường bay sau mỗi lần qua màn.
            wind = .38*seconds + .24*i
            climb = .67*seconds + i*2.53
            u = ((seconds+.54*sin(wind))/duration + .27 - .065*i) % 1.
            beat = (2.15 if species == GULL else 1.65) + .033*i
            phase = tau*(seconds*beat + .093*sin(climb)) + i*3.19
            flap = min(1., max(0., .34+.78*sin(climb)+.26*cos(wind)))
            a = u*tau+i*.63
            x = 1.34*u-.17
            y = level+.064*sin(a)+.033*sin(wind)+.022*(i%2)+.023*cos(climb)
            y += .004*flap*sin(phase-.35)
            size = (.091 if species == GULL else .102)*(1.-distance)*(1.+.082*cos(wind))
            if strip:
                y, size = .48+.14*sin(a)+.06*sin(wind), .41*(1.-distance)
            slope = .064*cos(a)*tau/duration+.01254*cos(wind)-.01541*sin(climb)
            yield Pose(species, x, y, size, .38+.44*cos(a)+.18*sin(wind),
                       atan2(-slope, 1.6*1.34/duration)*.52, .33*sin(a)+.19*cos(wind),
                       phase, flap, opacity=.94-distance*.44)
    if name in GARDENS:
        species, level = GARDENS[name]
        for i in range(4):
            a = seconds*(.46+i*.052)+2.72*i
            drift = seconds*.83+i*2.39
            phase = (3.18+i*.116)*tau*seconds+i*1.8+.72*sin(drift*2.)
            u = (seconds/(22.+i*2.)+.13+i*.27) % 1.
            x = u*1.36-.18+.043*sin(a*1.73)+.023*sin(drift)
            y = level+.092*sin(a)+.039*cos(a*2.2)+.021*cos(drift)+.008*sin(phase)
            size = (.073-.011*i)*(1+.17*cos(a)+.085*sin(drift))
            if strip:
                y, size = .5+.22*sin(a), .54-.071*i
            yield Pose(species if i != 2 else MONARCH, x, y, size, .78*sin(a),
                       .22+.32*cos(a*1.5), -.8+.29*sin(a), phase, .5+.5*cos(a))
    if name in LEAPS and not strip:
        for delay in ((0., .84) if name == "lagoon" else (0.,)):
            # Bao gồm cả lúc đầu nhô lên và lúc đuôi chìm xuống.
            animal = jump(name, seconds, delay)
            if animal.flex < 1.55:
                yield animal
    if name in FIELDS and not strip:
        for i in range(2):
            # Một đồng hồ cho cả sải chân và quãng đường. Đổi nhịp khi
            # tăng tốc, không cho thân trượt đều khi chân đang tì đất.
            t = seconds-i*.72+.53*sin(.43*seconds+i)+.11*sin(1.37*seconds+.4*i)
            u = (t/31.+.047*i) % 1.
            if u > .53:
                continue
            # Tì chân ngắn trước khi bật, sau đó rơi theo quỹ đạo parabol.
            stride = (t/(.49+i*.032)) % 1.
            air = min(1., stride/.77)
            rise = 4*air*(1.-air)
            ground = FIELDS[name]-.036*i+.006*sin(u*17.)
            size = .070-.014*i
            x = 2.28*u-.10-.0014*sin(tau*(stride+.115))
            y = ground-size*(.32+(.35+.058*sin(t*1.57))*rise)
            pitch = .19*(1.-2*air+2*max(0., stride-.77)/.23)
            yield Pose(HARE, x, y, size, -.16, pitch, .02, stride*tau, rise, ground)
