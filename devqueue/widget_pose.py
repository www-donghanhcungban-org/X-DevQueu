"""Articulated reliefs registered to 4K originals. One design unit = 16/3 pixels."""

import zlib
from math import cos, exp, sin, tau
from typing import NamedTuple

# The rectangle includes all of the cutout, even where feet are stationary.
BOUNDS = {
    "fox": (96, 32, 590, 450), "arctic": (50, 110, 390, 398),
    "tiger": (116, 10, 595, 450), "pride": (283, 100, 637, 440),
    "panda": (122, 0, 720, 450), "squirrel": (218, 86, 497, 390),
    "yak": (260, 158, 500, 385), "toucan": (211, 5, 555, 450),
    "elephant": (137, 20, 540, 450), "giraffe": (40, 16, 715, 450),
    "zebra": (0, 146, 710, 369), "turtle": (0, 0, 720, 376),
    "shark": (146, 100, 604, 300), "clown": (110, 90, 569, 367),
    "goldfish": (155, 0, 611, 419), "tang": (89, 56, 718, 340),
    "shoal": (0, 0, 720, 450),
}
SCENES = (*BOUNDS, "geese")
# Bounding rectangle and shoulder for each bird. IDs match the occlusion atlas.
FLOCK = (
    ((36, 77, 321, 310), 165, 237, -1),
    ((180, 12, 413, 218), 287, 145, -1),
    ((42, 279, 285, 450), 146, 395, -1),
    ((215, 177, 490, 450), 335, 363, -1),
    ((298, 134, 500, 277), 382, 216, 1),
    ((435, 170, 675, 336), 536, 233, 1),
)
# Each fish has a separate pivot and travelling body wave. Negative length faces left.
SCHOOL = (
    (513, 23, 121), (365, 15, 97), (356, 60, 111), (267, 62, 75), (474, 70, 119),
    (516, 105, 85), (397, 93, 62), (192, 121, -84), (304, 142, 164), (180, 160, 53),
    (537, 149, 86), (655, 129, 127), (610, 153, 51), (706, 166, -44), (552, 185, 72),
    (491, 213, 164), (616, 222, 108), (710, 245, 63), (236, 224, -99), (87, 237, -81),
    (158, 182, -52), (131, 216, -73), (209, 244, -58), (74, 269, -53), (154, 266, -59),
    (196, 277, -79), (353, 267, 150), (447, 257, -82), (534, 278, -87), (588, 304, 59),
    (95, 328, -65), (123, 331, -82), (195, 334, -103), (266, 338, -105), (367, 319, -89),
    (344, 344, -62), (427, 306, -82), (547, 341, -84), (609, 336, -65), (702, 369, -64),
    (181, 377, -83), (259, 391, -83), (306, 415, -82), (267, 426, -55), (388, 363, -62),
    (428, 390, -130), (493, 423, -99), (597, 396, -96), (543, 440, -97), (688, 401, -76),
)


def decode_skin(data):
    """One visibility byte per original texel, followed by a 960×600 reveal field."""
    try:
        raw = zlib.decompress(data[4:])
    except zlib.error as exc:
        raise ValueError("Lỗi dữ liệu chuyển động") from exc
    if data[:4] != b"DQ01" or len(raw) != 3840*2400+960*600*2:
        raise ValueError("Sai kích thước dữ liệu chuyển động")
    return raw


def breath(t, period):
    # Inhalation is shorter than exhalation, with a pause at the end of a breath.
    a = tau*t/period + .13*sin(t*.77)
    return .79*sin(a-.33*cos(a)) + .21*sin(2*a-.54)


def pulse(t, period, span):
    # A smooth, short action with a long quiet interval.
    d = (t + period*.5) % period - period*.5
    return exp(-((d/span)**2))


def blink(t):
    time = t + .19*sin(.74*t) + .073*sin(1.32*t)
    return max(pulse(time-2.4, 5.33, .092), pulse(time-8.12, 13.82, .084))


class Body(NamedTuple):
    rect: tuple
    owner: int
    bones: list
    eyes: list


def geese(t):
    for i, (box, x, y, direction) in enumerate(FLOCK):
        phase = (2.34+.085*i)*tau*t+2.43*i+.31*sin(.8*t+i)
        effort = .54+.46*sin(.76*t+i*1.53)
        stroke = (.36+.64*effort)*(.5+.5*sin(phase))
        lift = 2.8*sin(.89*t+i)+1.5*effort*cos(phase+.17)
        bones = []

        def joint(cx, cy, w, h, pivot_x, pivot_y, dx, dy, roll, pitch, target=bones):
            target.append((cx, cy, w, h, pivot_x, pivot_y, 12., .29,
                          dx, dy, roll, 0., pitch, 0., 0., .0))

        joint(x, y, 330, 325, x, y, 6*sin(.58*t+i*1.85), lift, .029*sin(.83*t+i), 0.)
        # Humerus leads the wrist. On recovery the primaries trail and fold.
        length = (125, 95, 78, 136, 44, 57)[i]
        joint(x-20, y+direction*length*.84, 166, length*.94, x, y, -3*stroke, 0.,
              direction*.13*stroke, direction*(.09+.89*stroke))
        tip = (.37+.63*effort)*(.5+.5*sin(phase-.83))
        joint(x-18, y+direction*length, 149, .69*length, x, y+direction*.48*length,
              -5*tip, 0., direction*.11*tip, direction*.36*tip)
        joint(x+82, y-22, 73, 28, x+44, y-12, 0., -lift*.34, .024*sin(i+1.1*t), 0.)
        yield Body(box, i+1, bones, [])


def pose(name, t):
    if name == "geese":
        return tuple(geese(t))

    bones, eyes = [], []

    def move(x, y, w, h, dx=0., dy=0., roll=0., pitch=0., yaw=0., scale=0., pivot=None,
             core=.13, depth=None):
        px, py = pivot or (x, y)
        radius = min(w, h)*.36 if depth is None else depth
        bones.append((x, y, w, h, px, py, radius, core, dx, dy, roll, scale, pitch, yaw, 0., 0.))

    def eye(x, y, w, h, theta=0., delay=0., bird=False):
        phase = t+delay
        gaze = .071*sin(.86*phase)+.053*sin(2.2*phase)
        eyes.append((x, y, w, h, theta, blink(phase), gaze, float(bird)))

    slow = sin(.48*t+.46*sin(.59*t))
    glance = .68*sin(1.05*t+.28*sin(1.9*t))+.32*cos(1.77*t)
    twitch = pulse(t-1.1, 4.76, .23)*sin(18*t)
    nod = .63*sin(.94*t)+.37*sin(1.83*t+.6)
    b = breath(t, 3.28)

    if name == "fox":
        move(319, 191, 173, 141, dy=-1.85*b, scale=.014*b)
        move(181, 145, 146, 156, 1.7*glance, 2.9*nod, .047*slow, .06*nod, .15*glance,
             pivot=(200, 209), core=.48)
        move(144, 72, 40, 52, roll=.19*twitch, pivot=(150, 109))
        move(232, 68, 41, 54, roll=-.09*sin(t*2.53)-.12*twitch, pivot=(214, 99))
        move(536, 386, 63, 167, dx=7.7*sin(.94*t)+2.9*sin(1.61*t), roll=-.025*slow)
        move(220, 182, 24, 20, dy=.56*sin(t*8.1))
        eye(180, 141, 10, 4.8, .22)
        eye(222, 141, 5, 4.6, -.26)
    elif name == "arctic":
        move(279, 265, 97, 100, dy=-1.9*b, scale=.018*b)
        move(305, 191, 96, 90, 1.3*glance, 2.35*nod, .064*slow, .08*nod, .13*glance,
             pivot=(288, 230), core=.52)
        move(287, 153, 22, 26, roll=.19*twitch, pivot=(296, 167))
        move(155, 323, 94, 41, dy=-2.35*(1.+slow), roll=.018*glance, pivot=(197, 341))
        eye(309, 194.5, 8, 3.4, .19)
        eye(336.5, 194.5, 3, 3)
    elif name == "tiger":
        move(391, 227, 155, 108, dy=-2.8*b, scale=.019*b)
        move(293, 115, 121, 127, 1.2*slow, 2.4*nod, .037*glance, .065*nod, .098*slow,
             pivot=(295, 164), core=.57)
        move(250, 55, 38, 29, roll=.14*twitch, pivot=(261, 70))
        move(344, 54, 37, 33, roll=.12*sin(16*t)*pulse(t-2.71, 6.3, .26), pivot=(332, 73))
        move(299, 161, 45, 27, dy=.9*b)
        move(179, 384, 36, 66, dx=.94*glance, dy=.95*slow)
        eye(269, 97, 9, 4, .21)
        eye(326, 97, 9, 4, -.21)
    elif name == "pride":
        move(477, 340, 97, 69, dy=-1.6*b, scale=.018*b)
        move(407, 218, 77, 98, dx=2.1*sin(.83*t), dy=1.6*cos(1.5*t), roll=.036*slow, yaw=.11*nod)
        move(473, 249, 88, 102, 1.4*glance, 2.3*nod, -.046*glance, .076*nod, -.09*slow,
             pivot=(477, 281), core=.57)
        move(467, 318, 34, 27, dy=2.6*breath(t, 1.83), pitch=.11*b)
        move(540, 205, 26, 29, roll=-.21*twitch, pivot=(526, 222))
        move(425, 200, 24, 29, roll=.1*glance, pivot=(439, 218))
        eye(383, 245, 7.5, 6, .36, 1.53)
        eye(444, 236.5, 9, 6, .22)
        eye(500, 239, 9, 5.6, -.18)
    elif name == "panda":
        chew = (.8+.2*slow)*sin(t*5.91+.5*sin(t*1.6))
        move(489, 273, 236, 199, dy=-2.3*b, scale=.012*b)
        move(384, 188, 234, 218, 1.7*glance, 2.4*nod, .032*slow, .05*nod, .067*glance,
             pivot=(457, 265), core=.4)
        move(365, 340, 62, 43, dx=2.6*cos(5.91*t), dy=4.8*chew, pitch=.081*chew)
        move(482, 315, 154, 110, dy=2.4*chew, roll=.039*chew, pivot=(381, 303))
        move(504, 49, 62, 72, roll=.08*twitch, pivot=(487, 85))
        eye(395, 183, 13, 10, -.5)
        eye(302, 206, 6, 9, .4)
    elif name == "squirrel":
        sniff = sin(15.2*t)*(.43+.57*pulse(t-.83, 2.43, .32))
        move(354, 305, 105, 56, dy=-1.3*breath(t, 1.24))
        move(342, 245, 104, 95, 1.61*glance, 2.76*nod, .118*glance, .082*nod, .12*slow,
             pivot=(352, 293), core=.42)
        move(345, 275, 24, 19, dx=.47*sniff, dy=1.07*sniff)
        move(397, 187, 70, 100, dx=4.65*sin(1.62*t), roll=.08*slow, pivot=(409, 237))
        move(295, 207, 29, 42, roll=.198*twitch, pivot=(309, 237))
        eye(371, 237, 6, 9, -.18)
        eye(307, 256, 4, 6, -.25)
    elif name == "yak":
        move(411, 290, 69, 64, dy=-1.65*b, scale=.018*b)
        move(370, 238, 118, 64, .83*slow, 1.8*nod, .055*glance, .044*nod, .081*slow,
             pivot=(376, 264), core=.56)
        move(395, 265, 24, 18, dx=1.16*cos(4.4*t), dy=1.52*sin(4.4*t))
        move(368, 295, 23, 57, dx=1.5*nod)
    elif name == "toucan":
        turn = .59*slow + .41*sin(1.36*t)
        move(452, 194, 85, 125, scale=.016*breath(t, 1.73))
        move(368, 78, 187, 118, dx=1.9*turn, dy=2.3*nod, roll=.083*turn, pitch=.09*nod,
             yaw=.205*glance, pivot=(426, 118), core=.59)
        move(333, 110, 108, 28, dy=1.53*pulse(t-1.76, 6.01, .24))
        move(451, 387, 69, 105, dx=2*nod, roll=-.061*slow, pivot=(454, 304))
        eye(415, 54, 6.7, 6.1, bird=True)
    elif name == "elephant":
        move(358, 238, 101, 190, scale=.012*breath(t, 5.48))
        move(351, 165, 102, 130, 2.55*slow, 2.1*nod, .036*glance, .043*nod, .087*slow)
        for side in (-1, 1):
            sweep = .5+.5*sin(2.16*t+.33*side+.94*slow)
            move(347+side*115, 141, 80, 118, dx=-side*4*sweep, dy=3*nod,
                 roll=.085*side*glance, yaw=side*.51*sweep, pivot=(349+side*56, 147))
        move(355, 284, 39, 132, dx=4.4*slow, roll=.017*glance)
        move(360, 367, 27, 94, dx=5.3*sin(1.45*t-.8), dy=-1.7*(1.+nod))
        for i, (x, y) in enumerate(((294, 56), (337, 46), (498, 384))):
            move(x, y, 16, 20, .85*sin(t*2.9+i*2), 1.1*cos(t*3.4+i), .18*sin(t*1.73+i),
                 pivot=(x+3, y+12))
        eye(301, 159, 4, 5, .6)
        eye(398, 161, 4, 5, -.6)

    elif name == "giraffe":
        for i, (x, y, k, side) in enumerate(((95, 70, 1., -1), (322, 160, .62, 1))):
            sweep = sin(.75*t+i*3.7)
            move(x-side*45*k, y+64*k, 59*k, 86*k, dx=2.7*k*sweep, roll=.032*sweep)
            move(x, y, 58*k, 68*k, dx=2.8*k*sweep, dy=1.76*k*cos(.61*t+i),
                 roll=.089*sin(.86*t+i), yaw=.19*glance, pivot=(x-side*12*k, y+18*k))
            move(x-side*11*k, y-5*k, 12*k, 11*k, dy=1.61*k*pulse(t-1.3*i, 2.35, .19))
            move(x-side*66*k, y+115*k, 46*k, 38*k, scale=.014*breath(t+i, 3.81))
        for i, (x, y) in enumerate(((273, 309), (661, 270), (566, 338))):
            k = .42 if i == 2 else 1.
            move(x, y, 34, 37, dx=1.65*k*sin(t+i*2.4), dy=2.45*k*cos(t*1.21+i*4),
                 roll=.071*k*sin(t*.8+i))
        move(387, 347, 27, 54, dx=3.61*glance, roll=.09*slow, pivot=(402, 322))
        move(456, 333, 59, 37, scale=.016*b)
        move(325, 267, 52, 32, scale=.014*breath(t+.53, 3.54))
        move(601, 249, 43, 30, scale=.013*breath(t+.94, 3.75))
    elif name == "zebra":
        for i, (x, y, k) in enumerate(((76, 228, .87), (162, 213, .74), (277, 228, .57),
                                       (355, 220, .7), (421, 253, .82), (638, 236, 1.))):
            a = .98*t+i*2.43+.29*sin(.42*t+i)
            move(x, y, 68*k, 79*k, dx=2.54*k*sin(a), dy=3.41*k*cos(1.2*a), roll=.079*k*sin(.88*a),
                 pitch=.06*k*cos(a), yaw=.14*k*sin(.5*a), pivot=(x-28*k, y+27*k), core=.29)
            move(x-2, y-26*k, 18, 19, roll=.24*react(t, i), pivot=(x, y-15*k))
            move(x-43*k, y+32*k, 49*k, 48*k, scale=.023*breath(t+i, 3.7))
        move(492, 282, 74, 43, dy=-1.3*b, scale=.018*b)
        move(204, 278, 70, 40, dy=-1.5*slow)
        move(322, 289, 56, 38, dy=-1.4*glance)
    elif name == "turtle":
        a = 1.57*t+.4*sin(.44*t)
        down = sin(a)
        move(393, 234, 797, 460, 2.53*slow, 6.73*cos(a-.49)+2.6*slow, .026*glance,
             pitch=.034*nod, yaw=.055*glance, core=.58)
        move(194, 225, 253, 67, dy=-3.2*down, roll=.162*down, pitch=.18*down, yaw=.25*cos(a),
             pivot=(356, 257), core=.54)
        move(84, 213, 146, 67, dy=-3*down, roll=.092*sin(a-.84), pivot=(206, 227))
        move(663, 102, 98, 107, dx=-5.6*down, dy=-3.6*down, roll=-.17*down, pitch=.31*cos(a-.63),
             pivot=(589, 173), core=.28)
        move(527, 166, 97, 81, dx=2.34*glance, dy=2.16*nod, roll=.035*slow, yaw=.11*glance)
        move(273, 276, 48, 45, dy=3.1*sin(a+.53), roll=.09*down)
        eye(518, 147, 16, 13, .43)
    elif name == "shark":
        cycle = 2.95*t+.43*slow
        move(380, 206, 455, 183, dx=-12.3*slow, dy=3.7*nod, roll=.018*glance, yaw=.065*sin(cycle), core=.48)
        move(486, 216, 139, 90, dy=2.6*sin(cycle-.31), yaw=.33*sin(cycle), pivot=(396, 214))
        move(552, 221, 53, 77, dy=3.46*sin(cycle-.77), roll=.132*sin(cycle-.61),
             yaw=.59*sin(cycle-.9), pivot=(490, 217), core=.32)
        move(384, 241, 58, 27, dy=1.7*nod, pitch=.23*glance, pivot=(341, 221))
        move(227, 217, 35, 21, dy=.86*breath(t, 1.9))
    elif name in ("clown", "tang"):
        right = name == "clown"
        sign = 1 if right else -1
        a = t*(6.2 if right else 4.4) + .41*cos(.76*t)
        x, y = (358, 228) if right else (398, 196)
        move(x, y, 583, 320, sign*(17.3*slow+3.3*nod), 6.3*glance+1.15*sin(a),
             .042*nod, .062*glance, .103*sin(a), core=.6)
        cx, cy = (196, 292) if right else (635, 218)
        move(cx, cy, 128, 144, dy=2.7*cos(a-.42), roll=.074*sin(a),
             yaw=.69*sin(a-.44), pivot=(cx+75*sign, cy-13*sign), core=.22)
        fx, fy = (395, 227) if right else (304, 213)
        move(fx, fy, 46, 51, roll=.12*sin(a*1.57), pitch=.29*cos(a*1.57), yaw=.42*sin(a*1.57),
             pivot=(fx+27*sign, fy+6))
        mx, my = (513, 194) if right else (135, 226)
        move(mx, my, 28, 25, dy=1.37*breath(t, 1.3))
    elif name == "goldfish":
        a = t*4.2+.51*nod
        move(347, 212, 391, 294, 6.73*slow, 7.02*nod, .052*glance, .05*slow, .18*glance)
        move(332, 239, 99, 93, 3.1*slow, 2.13*nod, yaw=.16*glance)
        move(494, 93, 156, 173, dy=4.7*cos(a), roll=.135*sin(a), pitch=.27*sin(a),
             yaw=.46*sin(a-.45), pivot=(385, 146))
        move(529, 171, 78, 72, dy=3.7*cos(a-.54), roll=.15*sin(a-.91), pivot=(460, 140))
        for i, (x, y) in enumerate(((252, 349), (426, 296))):
            wave = sin(6.17*t+.41*i)
            move(x, y, 73, 58, dy=2.31*wave, roll=.135*wave, pitch=.47*wave,
                 pivot=(289 if i == 0 else 378, y-26))
        move(303, 307, 34, 26, dy=1.74*breath(t, .96))
    else:
        # Neighbours overlap in projection. Keep the distant fish on a continuous
        # depth surface so a stroke never tears a hole in a smaller fish.
        for i, (x, y, length) in enumerate(SCHOOL):
            a = 1.89*i + t*(2.42+i*.016)
            k = abs(length)
            move(x, y, .54*k, .32*k, dx=.018*length*sin(.37*a), dy=.017*k*cos(.48*a),
                 roll=.031*sin(a), yaw=.172*sin(a-.41), pivot=(x+.2*length, y))
    return (Body(BOUNDS[name], 0, bones, eyes),)


def react(t, i):
    return sin(15*t+i)*pulse(t+i*.72, 5.74, .18)
