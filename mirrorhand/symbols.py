# SPDX-License-Identifier: FSL-1.1-MIT
"""Gives symbols without a text their names, such as «back» or «share».

    name_all([patch_of(ink_of(points))], [False]) -> ["back"]

A symbol is compared with drawings of our own, not with those of Apple or anybody else. A wrong name costs an AI more than none,
so a name counts only if it fits well and clearly better than every other one.
"""

import math
import re
from functools import cache

import numpy as np
from PIL import Image, ImageDraw

# Own drawings on a field of 100 x 100. L line, P area, O circle, E ellipse, R rounded box, A arc, H heart, S star, G gear.
# The number after the letter is the width of the line, 0 fills the shape. «!» erases, «|» separates shapes.
SYMBOLS = {
    "back": ("L14 66,10 28,50 66,90", "L10 92,50 10,50|L10 46,14 10,50 46,86"),
    "forward": ("L14 34,10 72,50 34,90", "L10 8,50 90,50|L10 54,14 90,50 54,86"),
    "up": ("L14 10,66 50,28 90,66", "L11 50,92 50,10|L11 16,44 50,10 84,44"),
    "down": ("L14 10,34 50,72 90,34", "L11 50,8 50,90|L11 16,56 50,90 84,56"),
    "choose": ("L12 24,38 50,12 76,38|L12 24,62 50,88 76,62",),
    "close": ("L12 12,12 88,88|L12 88,12 12,88",),
    "add": ("L12 50,8 50,92|L12 8,50 92,50",),
    "more": ("O0 13,50,10|O0 50,50,10|O0 87,50,10", "O0 50,13,10|O0 50,50,10|O0 50,87,10"),
    "menu": ("L9 8,20 92,20|L9 8,50 92,50|L9 8,80 92,80", "L9 8,34 92,34|L9 8,66 92,66", "L9 8,22 92,22|L9 8,50 70,50|L9 8,78 48,78",
        "O0 8,20,7|O0 8,50,7|O0 8,80,7|L8 28,20 94,20|L8 28,50 94,50|L8 28,80 94,80"),
    "search": ("O10 42,42,31|L12 65,65 90,90", "O16 40,40,28|L19 62,62 86,86", "O10 58,42,31|L12 35,65 10,90"),
    "share": ("L8 34,38 18,38 18,94 82,94 82,38 66,38|L8 50,64 50,8|L8 31,27 50,8 69,27",
        "O0 22,50,14|O0 76,18,14|O0 76,82,14|L7 22,50 76,18|L7 22,50 76,82", "L8 58,18 58,36 40,38 22,52 12,82 30,66 58,62 58,82 92,50 58,18",
        "P 58,14 58,34 38,37 20,52 8,86 30,68 58,64 58,84 94,49",
        "L8 44,12 14,12 14,92 86,92 86,72|L8 62,10 92,34 62,58 62,44 44,48 30,66 36,42 62,24 62,10"),
    "delete": ("L7 10,24 90,24|L7 36,22 40,10 60,10 64,22|L7 20,26 26,92 74,92 80,26|L6 40,40 42,78|L6 60,40 58,78",
        "L7 10,18 90,18|L7 36,16 40,6 60,6 64,16|L7 16,20 22,94 78,94 84,20|L6 42,38 44,76|L6 58,38 56,76",
        "P 18,28 82,28 75,94 25,94|L8 10,20 90,20|L7 38,16 42,8 58,8 62,16|!L6 40,42 42,80|!L6 60,42 58,80",
        "L8 4,50 30,20 94,20 94,80 30,80 4,50|L8 48,36 76,64|L8 76,36 48,64"),
    "edit": ("L7 10,90 18,64 70,12 88,30 36,82 10,90", "P 8,92 16,62 60,18 82,40 38,84|P 66,12 74,6 94,26 88,34",
        "L8 54,16 14,16 14,88 86,88 86,48|L13 42,60 88,12", "L8 54,16 14,16 14,88 86,88 86,48|L7 38,62 42,48 82,8 92,18 52,58 38,62"),
    "settings": ("G8 8,47,36|O8 50,50,14", "G0 8,48,35|!O0 50,50,15", "G8 6,47,35|O8 50,50,15", "G0 6,48,33|!O0 50,50,15",
        "G0 12,48,39|!O0 50,50,29|O0 50,50,9|L7 50,50 50,20|L7 50,50 24,65|L7 50,50 76,65"),
    "heart": ("H8", "H0", "O0 29,34,24|O0 71,34,24|P 7,43 28,30 72,30 93,43 56,90 44,90|O0 50,85,8"),
    "star": ("S8", "S0"),
    "home": ("L8 14,46 50,12 86,46|L8 22,42 22,90 78,90 78,42|L8 42,90 42,62 58,62 58,90",
        "P 50,6 96,48 84,50 84,92 60,92 60,62 40,62 40,92 16,92 16,50 4,48", "L9 16,90 16,40 50,11 84,40 84,90 64,90 64,60 36,60 36,90 16,90",
        "L8 14,46 50,12 86,46|L8 22,42 22,90 78,90 78,42"),
    "person": ("O0 50,28,20|P 12,92 14,76 26,62 50,56 74,62 86,76 88,92", "O8 50,28,18|L8 12,92 14,76 28,62 50,57 72,62 86,76 88,92 12,92",
        "O8 50,28,20|A8 50,94,38,180,360", "O8 50,28,20|R8 14,60,86,94,16"),
    "camera": ("R0 4,24,96,86,13|P 28,28 38,12 62,12 72,28|!O7 50,54,20", "R8 6,24,94,86,13|L8 28,24 38,12 62,12 72,24|O8 50,54,17"),
    "microphone": ("R0 35,4,65,60,15|A8 50,46,30,0,180|L8 50,76 50,94|L8 32,94 68,94", "R8 35,4,65,60,15|A8 50,46,30,0,180|L8 50,76 50,94|L8 32,94 68,94",
        "R0 35,4,65,60,15|A8 50,46,30,0,180|L8 50,76 50,96", "R8 35,4,65,60,15|A8 50,46,30,0,180|L8 50,76 50,96"),
    "play": ("P 18,8 90,50 18,92", "L8 22,12 86,50 22,88 22,12", "L16 24,16 84,50 24,84 24,16|P 24,16 84,50 24,84"),
    "pause": ("R0 18,8,42,92,5|R0 58,8,82,92,5", "R8 18,8,42,92,7|R8 58,8,82,92,7", "R6 14,6,37,94,9|R6 63,6,86,94,9", "L8 30,8 30,92|L8 70,8 70,92"),
    "next": ("P 6,14 50,50 6,86|P 48,14 92,50 48,86", "L7 8,24 42,50 8,76 8,24|P 8,24 42,50 8,76|L7 58,24 92,50 58,76 58,24|P 58,24 92,50 58,76",
        "P 14,12 74,50 14,88|L10 84,14 84,86"),
    "previous": ("P 94,14 50,50 94,86|P 52,14 8,50 52,86", "L7 92,24 58,50 92,76 92,24|P 92,24 58,50 92,76|L7 42,24 8,50 42,76 42,24|P 42,24 8,50 42,76",
        "P 86,12 26,50 86,88|L10 16,14 16,86"),
    "send": ("P 4,48 94,6 60,94 44,58|!L6 44,58 90,10", "L7 6,46 92,8 58,92 42,58 6,46|L6 42,58 92,8", "P 8,8 96,50 8,92 22,56 64,50 22,44",
        "L7 10,10 94,50 10,90 24,50 10,10|L7 24,50 60,50"),
    "download": ("L9 50,6 50,66|L9 26,44 50,68 74,44|L9 12,92 88,92", "L9 50,6 50,78|L9 24,54 50,80 76,54|L9 10,94 90,94",
        "L8 34,34 16,34 16,94 84,94 84,34 66,34|L8 50,6 50,70|L8 30,51 50,71 70,51",
        "L8 30,62 18,60 10,46 20,32 32,32 42,14 66,14 74,34 90,42 88,58 72,62|L8 50,40 50,92|L8 34,76 50,92 66,76",
        "L9 36,66 18,66 8,50 18,34 30,30 42,12 64,14 74,32 92,42 92,58 80,66 64,66|L9 50,38 50,92|L9 36,78 50,92 64,78",
        "L9 50,6 50,62|L9 28,42 50,64 72,42|L9 10,66 10,92 90,92 90,66"),
    "check": ("L12 10,54 38,82 90,20",),
    "info": ("O0 50,16,9|L13 50,42 50,88", "O0 50,16,8|L10 38,42 52,42 52,86|L10 36,87 66,87"),
    "help": ("L11 28,30 34,14 50,8 66,14 72,30 64,44 50,54 50,68|O0 50,88,8",),
    "warning": ("L8 50,10 94,88 6,88 50,10|L8 50,38 50,60|O0 50,74,6", "P 50,4 98,92 2,92|!L9 50,36 50,60|!O0 50,76,7", "L12 50,6 50,62|O0 50,86,9"),
    "refresh": ("A9 50,54,36,-25,275|P 48,0 78,18 48,38", "A9 50,52,38,10,320|L9 86,8 86,34 60,34", "A9 50,54,36,-65,240|L9 74,6 74,26 94,26",
        "A9 50,50,38,20,170|A9 50,50,38,200,350|L9 88,12 88,36 64,36|L9 12,88 12,64 36,64", "A9 50,58,34,-35,262|L9 42,6 60,24 42,42"),
    "cart": ("L8 2,12 18,12 32,64 82,64 92,26 22,26|O0 40,86,8|O0 74,86,8", "L8 2,10 18,10 30,66 84,66|P 20,20 96,20 86,56 28,56|O0 38,86,8|O0 76,86,8",
        "R8 14,30,86,94,9|A8 50,32,17,180,360", "R0 14,30,86,94,9|A8 50,30,17,180,360"),
    "bell": ("A8 50,40,28,180,360|L8 22,40 21,60 9,77 91,77 79,60 78,40|A8 50,80,11,0,180",
        "A0 50,40,30,180,360|P 20,38 80,38 82,58 94,78 6,78 18,58|A0 50,82,12,0,180",
        "A8 50,40,28,180,360|L8 22,40 21,60 9,77 91,77 79,60 78,40|A8 50,80,11,0,180|!O0 74,26,24|O0 74,26,19"),
    "chat": ("R8 6,10,94,76,32|L8 26,72 18,92 44,77", "R0 4,8,96,78,34|P 20,66 12,94 48,76", "R8 6,12,94,74,8|L8 26,74 26,92 46,75",
        "R0 6,12,94,74,8|P 24,70 24,94 50,72", "O8 52,48,40|L8 20,72 8,92 36,86", "O0 52,48,44|P 14,60 4,96 44,88",
        "O7 52,48,41|L7 20,72 8,92 36,86|L7 36,40 68,40|L7 36,58 56,58"),
    "wifi": ("A9 50,86,74,225,315|A9 50,86,46,225,315|O0 50,80,11",),
    "bluetooth": ("L9 24,28 74,70 50,92 50,8 74,30 24,72",),
    "calendar": ("R8 10,16,90,90,10|L10 10,34 90,34|L8 30,6 30,20|L8 70,6 70,20",
        "R8 10,16,90,90,10|L16 12,28 88,28|O0 32,54,6|O0 50,54,6|O0 68,54,6|O0 32,72,6|O0 50,72,6"),
    "lock": ("R0 16,44,84,94,10|A9 50,40,20,180,360|L9 30,40 30,46|L9 70,40 70,46", "R8 18,44,82,92,10|A8 50,38,20,180,360|L8 30,38 30,44|L8 70,38 70,44"),
    "mail": ("R8 6,18,94,82,10|L7 8,24 50,56 92,24", "R0 4,16,96,84,10|!L6 6,24 50,58 94,24"),
    "phone": ("P 20,8 36,8 42,32 32,40 44,60 62,70 70,60 92,66 92,82 80,94 60,90 30,70 10,40 8,20",
        "L8 20,10 36,10 42,32 32,40 44,58 62,68 70,58 92,66 90,82 78,92 58,88 30,68 12,40 10,20 20,10"),
    "video": ("R0 4,24,66,76,12|P 72,44 96,28 96,72 72,56", "R8 6,24,66,76,12|L8 68,46 94,30 94,70 68,54"),
    "bookmark": ("L8 24,8 76,8 76,92 50,70 24,92 24,8", "P 20,6 80,6 80,96 50,72 20,96"),
    "location": ("O8 50,38,28|O0 50,38,9|L8 26,54 50,94 74,54", "O0 50,36,32|P 22,50 78,50 50,96|!O0 50,36,12"),
    "moon": ("P 40,8 34,28 38,50 52,66 72,72 92,68 78,86 54,94 30,88 12,70 8,46 16,24",
        "L8 40,10 34,28 38,50 52,66 72,72 90,68 78,86 54,92 30,86 14,70 10,46 18,24 40,10"),
    "eye": ("L8 4,50 22,30 50,20 78,30 96,50 78,70 50,80 22,70 4,50|O8 50,50,14", "P 2,50 22,28 50,18 78,28 98,50 78,72 50,82 22,72|!O6 50,50,17"),
    "folder": ("L8 8,20 38,20 48,32 92,32 92,84 8,84 8,20", "P 4,16 40,16 50,28 96,28 96,88 4,88"),
    "document": ("L8 20,8 60,8 82,30 82,92 20,92 20,8|L7 58,10 58,32 80,32", "P 16,4 56,4 56,34 86,34 86,96 16,96|P 62,6 84,28 62,28"),
    "photo": ("R8 6,14,94,86,12|O8 32,38,8|L8 10,76 36,56 52,70 70,48 92,68",),
    "volume": ("P 4,34 24,34 50,12 50,88 24,66 4,66|A8 50,50,24,-50,50|A8 50,50,42,-50,50",
        "L8 6,36 24,36 48,14 48,86 24,64 6,64 6,36|A8 50,50,22,-50,50|A8 50,50,40,-50,50"),
    "copy": ("R8 30,30,92,92,10|L8 18,68 8,68 8,8 70,8 70,18", "R8 34,8,88,70,10|L8 22,30 12,30 12,92 66,92 66,82"),
    "link": ("L9 42,34 22,34 10,50 22,66 42,66|L9 58,34 78,34 90,50 78,66 58,66|L9 34,50 66,50",),
    "flag": ("L9 16,6 16,96|P 16,10 88,10 72,34 88,58 16,58", "L9 16,6 16,96|L8 16,12 84,12 70,34 84,56 16,56"),
    "filter": ("L8 6,10 94,10 60,50 60,84 40,92 40,50 6,10", "L8 6,28 94,28|L8 6,72 94,72|O0 32,28,13|O0 68,72,13"),
    "open": ("L10 14,86 86,14|L10 40,14 86,14 86,60", "L8 56,12 12,12 12,88 88,88 88,44|L8 46,54 90,10|L8 64,10 90,10 90,36"),
    "apps": ("O0 14,14,12|O0 50,14,12|O0 86,14,12|O0 14,50,12|O0 50,50,12|O0 86,50,12|O0 14,86,12|O0 50,86,12|O0 86,86,12",),
    "page menu": ("R8 8,8,92,54,14|L8 8,74 92,74|L8 8,92 60,92",),
    "÷": ("L11 8,50 92,50|O0 50,20,10|O0 50,80,10",),
    "%": ("O9 22,28,14|O9 78,72,14|L9 74,8 26,92",),
    "±": ("L8 22,6 22,42|L8 4,24 40,24|L8 60,82 96,82|L8 82,8 18,92", "L9 50,6 50,66|L9 14,36 86,36|L9 14,94 86,94"),
    "globe": ("O6 50,50,44|L6 6,50 94,50|L6 50,6 50,94|E6 50,50,20,44",),
    "reply": ("L7 6,42 46,10 46,27 66,30 84,44 93,66 94,88 82,68 66,59 46,57 46,75 6,42",
        "P 4,42 46,6 46,25 68,28 88,42 97,64 97,92 84,70 66,61 46,60 46,78", "L9 34,12 8,38 34,64|L9 8,38 56,38 78,50 92,86"),
    "undo": ("L9 30,10 8,30 30,50|L9 8,30 62,30|A9 62,58,28,-90,90|L9 62,86 34,86", "L9 14,8 14,44 50,44|L9 14,44 34,22 58,14 80,24 88,46 80,64 50,94"),
    "redo": ("L9 70,10 92,30 70,50|L9 92,30 38,30|A9 38,58,28,90,270|L9 38,86 66,86", "L9 86,8 86,44 50,44|L9 86,44 66,22 42,14 20,24 12,46 20,64 50,94"),
    "archive": ("R8 6,12,94,34,5|L8 14,36 14,84 20,90 80,90 86,84 86,36|L8 38,54 62,54", "R0 4,10,96,36,6|R0 12,42,88,94,9|!L9 38,58 62,58"),
    "inbox": ("L8 8,58 24,16 76,16 92,58 92,86 8,86 8,58|L8 8,58 34,58 40,70 60,70 66,58 92,58",),
    "attachment": ("L8 68,30 68,72 65,83 56,89 44,89 35,83 32,72 32,20 34,13 40,9 48,9 54,13 56,20 56,68 53,73 47,73 44,68 44,34",
        "L8 76,49 47,77 38,82 27,80 20,73 18,62 23,53 58,18 64,15 71,16 76,21 77,28 74,34 42,66 36,68 32,64 34,58 57,35"),
    "emoji": ("O0 34,38,8|O0 66,38,8|A9 50,52,28,20,160",),
    "mute": ("P 10,36 28,36 54,14 54,86 28,64 10,64|!L20 12,10 88,90|L8 12,10 88,90", "P 4,34 22,34 48,12 48,88 22,66 4,66|L8 64,36 94,64|L8 94,36 64,64",
        "L8 6,36 22,36 46,14 46,86 22,64 6,64 6,36|L8 64,36 94,64|L8 94,36 64,64",
        "R0 35,4,65,60,15|A8 50,46,30,0,180|L8 50,76 50,94|L8 32,94 68,94|!L20 12,10 88,90|L8 12,10 88,90",
        "R8 35,4,65,60,15|A8 50,46,30,0,180|L8 50,76 50,94|L8 32,94 68,94|!L20 12,10 88,90|L8 12,10 88,90"),
    "hide": ("L8 4,50 22,30 50,20 78,30 96,50 78,70 50,80 22,70 4,50|O8 50,50,14|!L20 12,10 88,90|L8 12,10 88,90",
        "P 2,50 22,28 50,18 78,28 98,50 78,72 50,82 22,72|!O6 50,50,17|!L20 12,10 88,90|L8 12,10 88,90"),
    "people": ("O7 36,28,14|L7 6,84 8,70 20,60 36,56 52,60 64,70 66,84 6,84|O7 72,34,11|L7 66,58 76,57 88,63 94,73 94,82 78,82",
        "O0 36,30,17|P 4,88 6,70 18,60 36,56 54,60 66,70 68,88|O0 73,35,13|P 74,86 73,70 62,58 74,55 90,62 96,74 96,86"),
    "map": ("L7 6,24 34,12 66,26 94,14 94,76 66,88 34,74 6,86 6,24|L7 34,12 34,74|L7 66,26 66,88",
        "P 4,22 32,10 32,76 4,88|P 37,10 63,22 63,90 37,78|P 68,24 96,12 96,78 68,90"),
    "payment card": ("R8 4,20,96,80,10|L12 4,40 96,40|L7 18,62 34,62", "R0 2,18,98,82,12|!L10 2,40 98,40|!L7 16,62 34,62"),
    "sort": ("L9 28,92 28,10|L9 8,30 28,10 48,30|L9 72,8 72,90|L9 52,70 72,90 92,70",),
    "checklist": ("L7 4,22 12,32 26,10|L7 4,72 12,82 26,60|L8 44,22 96,22|L8 44,72 96,72",),
    "grid": ("R0 6,6,44,44,8|R0 56,6,94,44,8|R0 6,56,44,94,8|R0 56,56,94,94,8", "R8 10,10,40,40,8|R8 60,10,90,40,8|R8 10,60,40,90,8|R8 60,60,90,90,8"),
    "shuffle": ("L8 6,26 22,26 64,74 90,74|L8 6,74 22,74 64,26 90,26|L8 78,12 92,26 78,40|L8 78,60 92,74 78,88",),
    "repeat": ("L8 8,50 8,38 20,28 88,28|L8 76,12 92,28 76,44|L8 92,50 92,62 80,72 12,72|L8 24,56 8,72 24,88",
        "L8 6,36 22,18 38,36|L8 22,20 22,72 30,80 56,80|L8 94,64 78,82 62,64|L8 78,80 78,28 70,20 44,20"),
    "full screen": ("L9 12,12 88,88|L9 12,44 12,12 44,12|L9 88,56 88,88 56,88", "L9 88,12 12,88|L9 56,12 88,12 88,44|L9 44,88 12,88 12,56",
        "L9 12,12 40,40|L9 12,38 12,12 38,12|L9 60,60 88,88|L9 88,62 88,88 62,88",
        "L9 10,34 10,10 34,10|L9 66,10 90,10 90,34|L9 90,66 90,90 66,90|L9 34,90 10,90 10,66"),
    "translate": ("L7 4,18 56,18|L7 30,6 30,18|L7 46,18 36,40 8,64|L7 16,32 30,50 52,62|L8 46,94 68,40 90,94|L7 54,78 82,78",),
    "sparkles": ("P 58,22 66,52 96,60 66,68 58,98 50,68 20,60 50,52|P 24,14 28,30 44,34 28,38 24,54 20,38 4,34 20,30|"
        "P 48,0 50,10 60,12 50,14 48,24 46,14 36,12 46,10",
        "P 50,4 59,41 96,50 59,59 50,96 41,59 4,50 41,41",
        "P 38,4 45,33 74,40 45,47 38,76 31,47 2,40 31,33|P 76,56 80,72 96,76 80,80 76,96 72,80 56,76 72,72",
        "P 40,22 48,52 78,60 48,68 40,98 32,68 2,60 32,52|P 78,2 82,18 98,22 82,26 78,42 74,26 58,22 74,18",
        "P 40,12 48,42 78,50 48,58 40,88 32,58 2,50 32,42|P 80,2 83,15 96,18 83,21 80,34 77,21 64,18 77,15|"
        "P 82,70 85,81 96,84 85,87 82,98 79,87 68,84 79,81"),
    "flash": ("P 60,4 18,56 46,56 38,96 82,42 54,42", "L8 60,8 20,56 48,56 40,92 80,42 52,42 60,8"),
    "hang up": ("P 2,56 8,40 26,30 50,27 74,30 92,40 98,56 96,68 88,72 72,66 68,54 50,50 32,54 28,66 12,72 4,68",),
    "hide keyboard": ("R7 4,6,96,64,9|O0 20,22,5|O0 35,22,5|O0 50,22,5|O0 65,22,5|O0 80,22,5|O0 28,35,5|O0 43,35,5|O0 58,35,5|O0 73,35,5|"
        "L6 30,49 70,49|L8 34,78 50,92 66,78",),
    "QR code": ("R8 10,10,38,38,2|O0 24,24,6|R8 62,10,90,38,2|O0 76,24,6|R8 10,62,38,90,2|O0 24,76,6|R0 58,58,70,70,0|R0 82,58,94,70,0|"
        "R0 70,70,82,82,0|R0 58,82,70,94,0|R0 82,82,94,94,0",),
    "print": ("R8 6,32,94,72,10|L8 26,30 26,10 74,10 74,30|!R0 26,56,74,92,3|R8 26,56,74,92,3",
        "R0 4,30,96,74,12|R0 24,8,76,24,3|!R0 24,52,76,92,4|R8 28,56,72,90,3"),
    "power": ("A9 50,54,38,-62,242|L9 50,6 50,50", "A16 50,54,38,-55,235|L15 50,8 50,46"),
    "screen mirroring": ("L8 20,68 4,68 4,8 76,8 76,22|!R0 18,20,100,94,12|R8 24,26,94,88,9|R0 37,39,81,75,2",
        "R8 28,36,94,86,9|L8 18,64 6,64 6,14 74,14 74,26"),
    "sun": ("O0 50,50,22|L8 50,6 50,14|L8 50,86 50,94|L8 6,50 14,50|L8 86,50 94,50|L8 19,19 25,25|L8 75,75 81,81|L8 19,81 25,75|L8 75,25 81,19",
        "O8 50,50,20|L8 50,6 50,14|L8 50,86 50,94|L8 6,50 14,50|L8 86,50 94,50|L8 19,19 25,25|L8 75,75 81,81|L8 19,81 25,75|L8 75,25 81,19"),
    "alarm": ("O8 50,56,36|L8 50,34 50,56 34,56|L11 8,22 24,8|L11 92,22 76,8|L8 24,84 14,96|L8 76,84 86,96",),
    "music": ("L9 32,82 32,18 88,6 88,70|L12 32,24 88,12|E0 20,82,16,12|E0 76,71,16,12", "L9 62,80 62,8 90,20|E0 46,80,20,14"),
    "calculator": ("R0 16,2,84,98,12|!R0 28,14,72,34,3|!O0 34,50,6|!O0 50,50,6|!O0 66,50,6|!O0 34,66,6|!O0 50,66,6|!O0 66,66,6|!O0 34,82,6|"
        "!O0 50,82,6|!O0 66,82,6",),
    "rotation lock": ("A7 46,50,42,45,340|P 72,34 100,34 86,54|R0 32,46,60,68,3|A6 46,44,9,180,360|L6 37,44 37,48|L6 55,44 55,48",),
    "timer": ("A9 50,50,40,-90,215|L9 50,10 50,26|P 26,32 32,26 58,50 52,58",),
    "flashlight": ("P 28,4 72,4 72,14 28,14|P 28,19 72,19 62,44 62,90 56,96 44,96 38,90 38,44|!L7 50,50 50,58",),
    "key": ("O10 68,32,22|L10 52,48 12,88 12,94|L10 28,74 40,86", "O9 66,34,24|L9 48,50 8,90 8,94 26,94 26,82 38,82 38,70 50,70 56,58|O0 74,28,5"),
    "like": ("L8 30,46 48,8 58,10 60,24 56,40 86,40 94,50 84,86 74,92 42,92 30,84 30,46|L8 8,46 8,90",
        "P 32,44 48,4 60,6 64,22 58,38 88,38 98,50 86,90 76,96 42,96 32,88|R0 4,44,24,96,6"),
    "dislike": ("L8 30,54 48,92 58,90 60,76 56,60 86,60 94,50 84,14 74,8 42,8 30,16 30,54|L8 8,54 8,10",
        "P 32,56 48,96 60,94 64,78 58,62 88,62 98,50 86,10 76,4 42,4 32,12|R0 4,4,24,56,6"),
    "waveform": ("L8 8,38 8,62|L8 25,24 25,76|L8 42,8 42,92|L8 58,28 58,72|L8 75,18 75,82|L8 92,38 92,62",
        "L10 14,38 14,62|L10 38,14 38,86|L10 62,28 62,72|L10 86,40 86,60"),
    "unlock": ("R8 20,46,80,94,8|A8 64,30,17,180,360|L8 47,30 47,46",),
    # Only the hands: circles are taken off before comparing
    "clock": ("L10 50,8 50,54 80,72", "L10 50,8 50,54 14,54"),
    "dot": ("O0 50,50,46",),  # the chosen one of several
    # Look-alikes: a symbol that is closest to one of these stays without a name
    "": ("R0 42,2,58,98,4", "O0 6,50,6|O0 35,50,6|O0 65,50,6|O0 94,50,6", "O7 50,50,44", "O14 50,50,40", "O7 50,50,44|O0 50,50,28", "R0 6,6,94,94,4",
        "R0 6,6,94,94,22", "R8 8,8,92,92,4", "R8 8,8,92,92,22", "R0 2,24,98,76,10", "R8 4,26,96,74,10", "R0 2,30,98,70,20", "R0 24,2,76,98,10",
        "R8 26,4,74,96,10", "P 50,8 96,92 4,92", "P 4,8 96,8 50,92", "P 82,8 10,50 82,92", "L8 50,10 92,88 8,88 50,10", "P 50,2 98,50 50,98 2,50",
        "L8 50,4 96,50 50,96 4,50 50,4", "R0 2,42,98,58,4", "P 50,4 88,18 84,58 50,96 16,58 12,18", "L8 50,6 86,20 82,56 50,94 18,56 14,20 50,6",
        "P 50,2 80,50 76,78 50,94 24,78 20,50", "R8 4,28,86,72,10|L8 96,42 96,58|R0 14,38,60,62,4", "R8 22,14,78,94,8|L8 40,6 60,6|R0 32,46,68,84,4",
        "E10 50,50,28,44", "E16 50,50,26,42", "L12 14,94 14,6 86,94 86,6", "L12 20,6 20,94|L10 20,8 66,14 70,36 22,48 74,58 74,86 20,92",
        "L12 8,94 50,6 92,94|L10 24,62 76,62", "L12 84,24 62,8 34,10 14,32 14,68 34,90 62,92 84,76", "L9 10,30 90,30 70,12|L9 90,70 10,70 30,88",
        "R0 4,14,96,86,8|!L10 4,34 96,34", "L10 86,14 14,86|L10 60,86 14,86 14,40", "L11 20,8 46,8 72,20 82,50 72,80 46,92 20,92 20,8",
        "L10 86,86 14,14|L10 14,60 14,14 60,14", "L12 6,6 94,94",
        "L8 24,70 14,66 6,54 12,40 24,36 32,20 50,14 66,20 74,36 88,42 94,56 86,68 76,70 24,70|!L18 12,6 88,94|L8 12,6 88,94",
        "R8 20,6,80,94,8|O0 36,30,6|O0 50,30,6|O0 64,30,6|O0 36,50,6|O0 50,50,6|O0 64,50,6|O0 36,70,6|O0 50,70,6|O0 64,70,6"),
}
FRAMED = "clock", "dot"  # names only for what stands in a circle or a box
SIDE, FILL = 24, 20  # points: every symbol is brought to this size before it is compared
SURE, AHEAD = .98, .025  # likeness to a drawing plus the distance to the next name, and this distance alone
FAINT = 12  # grey levels: what differs less from the ground is no symbol


def _outline(kind, numbers):
    """Corners of the shapes that are easier to compute than to write down."""
    turn = np.linspace(0, 2 * math.pi, 48)
    if kind == "H":
        return [(50 + 44 * math.sin(t) ** 3, 47 - 2.75 * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))) for t in turn]
    if kind == "S":
        return [(50 + r * math.sin(i * math.pi / 5), 53 - r * math.cos(i * math.pi / 5)) for i in range(10) for r in [20 if i % 2 else 47]]
    teeth, far, near = numbers
    return [(50 + r * math.sin(a), 50 - r * math.cos(a)) for i in range(int(teeth)) for at, r in ((-.95, near), (-.5, far), (.5, far), (.95, near))
            for a in [(2 * i + at) * math.pi / teeth]]


def _draw(symbol, bold):
    """One drawing as grey picture; bold makes the lines wider or thinner."""
    k, edge = 1.2, 10
    image = Image.new("L", (140, 140))
    pen = ImageDraw.Draw(image)
    for shape in symbol.split("|"):
        kind, width, numbers = re.fullmatch(r"!?([A-Z])(\d*) ?(.*)", shape).groups()
        numbers, colour = [float(n) for n in re.findall(r"-?\d+", numbers)], 0 if shape[0] == "!" else 255
        line = max(1, round(float(width or 0) * bold * k)) if float(width or 0) else 0
        if kind in "LPHSG":
            corners = [(x * k + edge, y * k + edge) for x, y in (_outline(kind, numbers) if kind in "HSG" else zip(numbers[::2], numbers[1::2], strict=True))]
            if not line:
                pen.polygon(corners, colour)
                continue
            corners += corners[:1] if kind in "HSG" else []
            pen.line(corners, colour, line, "curve")
            for x, y in corners:
                pen.ellipse((x - line / 2, y - line / 2, x + line / 2, y + line / 2), colour)
            continue
        x, y, a, b = numbers[:4] if len(numbers) > 3 else (*numbers, numbers[2])
        if kind in "OAE":
            b = b if kind == "E" else a
            x, y, a, b = x - a, y - b, x + a, y + b
        x, y, a, b = x * k + edge - line / 2, y * k + edge - line / 2, a * k + edge + line / 2, b * k + edge + line / 2
        box, look = (x, y, a, b), {"outline": colour, "width": line} if line else {"fill": colour}
        if kind == "R":
            pen.rounded_rectangle(box, numbers[4] * k + line / 2, **look)
        elif kind == "A":
            pen.arc(box, *numbers[3:], colour, line) if line else pen.chord(box, *numbers[3:], colour)
        else:
            pen.ellipse(box, **look)
    return np.asarray(image)


def patch_of(ink):
    """Ink (0 to 255) cut out, brought to FILL points on its longer side and put in the middle of a square."""
    rows, columns = (np.flatnonzero((ink > 100).any(axis)) for axis in (1, 0))
    if not len(rows):
        return None
    cut = ink[rows[0]: rows[-1] + 1, columns[0]: columns[-1] + 1]
    k = FILL / max(cut.shape)
    h, w = (max(1, round(n * k)) for n in cut.shape)
    patch, y, x = np.zeros((SIDE, SIDE), np.float32), (SIDE - h) // 2, (SIDE - w) // 2
    patch[y: y + h, x: x + w] = Image.fromarray(cut.astype(np.uint8)).resize((w, h), Image.Resampling.BOX if k < 1 else Image.Resampling.BICUBIC)
    return patch


def _blur(radius):
    k = np.exp(-((np.arange(SIDE)[:, None] - np.arange(SIDE)) ** 2) / (2 * radius ** 2))
    return (k / k.sum(1, keepdims=True)).astype(np.float32)


_SOFT, _WIDE = _blur(.7), _blur(1.3)[::2]


def _compare(patches):
    """Where edges run, sorted by four directions, as vectors of length 1. Wide and thin drawings of one symbol come out alike."""
    dy, dx = np.gradient(_SOFT @ np.asarray(patches) @ _SOFT.T, axis=(1, 2))
    strength, angle = np.hypot(dx, dy), np.arctan2(dy, dx)
    maps = [strength * np.clip((np.abs(np.cos(angle - i * math.pi / 4)) - .7071) / .2929, 0, 1) for i in range(4)]
    vectors = (_WIDE @ np.stack(maps, 1) @ _WIDE.T).reshape(len(patches), -1)
    return vectors / (np.linalg.norm(vectors, axis=1, keepdims=True) + 1e-6)


@cache
def _known():
    drawn = [(name, patch_of(_draw(symbol, bold))) for name, symbols in SYMBOLS.items() for symbol in symbols for bold in (.7, 1, 1.4)]
    return np.array([name for name, _ in drawn]), _compare([patch for _, patch in drawn])


def name_all(patches, framed):
    """The name of each patch, «» if no drawing is close enough. framed: whether it stood in a circle or a box."""
    if not patches:
        return []
    names, known = _known()
    # A matrix product would start threads on all cores for one millisecond of work
    likeness = np.einsum("ij,kj->ik", _compare(patches), known)
    out = []
    for row, ring in zip(likeness, framed, strict=True):
        name = names[row.argmax()]
        ahead = row.max() - row[names != name].max()
        out.append(str(name) if row.max() + ahead >= SURE and ahead >= AHEAD and (ring or name not in FRAMED) else "")
    return out


def is_like(name, patch):
    """Whether a patch is closer to this name than to all others, however little: for a place where it is to be expected."""
    names, known = _known()
    likeness = np.einsum("ij,kj->ik", _compare([patch]), known)[0]
    return names[likeness.argmax()] == name and likeness.max() > .85


def ink_of(points, others=None):
    """How far each point (height, width, 3) is from the colour of the ground, 0 to 255. The ground is what lies at the border.

    others: points that belong to something else and do not count.
    """
    border = np.concatenate([points[0], points[-1], points[:, 0], points[:, -1]])
    ink = np.abs(points - np.median(border, 0)).max(2)
    if others is not None:
        ink[others] = 0
    top = ink.max()
    return np.minimum(ink * (280 / top), 255) if top > FAINT else np.zeros_like(ink)


def unframe(points, ink, own=None):
    """(«circle» or «box», filled, what is inside as ink or None) if the symbol is a ring, a disc or a box, else («», False, None).

    own: where edges of this symbol run. That shows a disc of glass, whose rim is much fainter than the symbol on it.
    """
    found = _frame(points, ink > 100)
    if found[0] or own is None or min(ink.shape) < 40:
        return found
    found = _frame(points, own)
    return found if found[0] == "circle" and found[2] is not None else ("", False, None)


def _frame(points, dark):
    """The same for points that count as ink."""
    no = "", False, None
    rows, columns = (np.flatnonzero(dark.any(axis)) for axis in (1, 0))
    h, w = (int(n[-1] - n[0]) + 1 if len(n) else 0 for n in (rows, columns))
    if min(h, w) < 12 or not .8 < w / h < 1.25:
        return no
    points, dark = (a[rows[0]: rows[-1] + 1, columns[0]: columns[-1] + 1] for a in (points, dark))
    y, x = np.indices((h, w))
    y, x = (y - (h - 1) / 2) / (h / 2), (x - (w - 1) / 2) / (w / 2)
    far, corner, way = np.hypot(x, y), np.maximum(np.abs(x), np.abs(y)), ((np.arctan2(y, x) / math.pi + 1) * 11.99).astype(int)
    rim = dark & (far > .78) & ((far < 1.02) | (corner > .7))  # in the corners of a box it lies further out
    if len(np.unique(way[rim])) < 24:
        return no  # open, such as «refresh» or a letter C
    corners = [dark[(far > 1.08) & (far < 1.3) & (x * a > 0) & (y * b > 0)].mean() for a in (-1, 1) for b in (-1, 1)]
    if max(corners) > .3 > 3 * min(corners):
        return no  # neither round nor a box: a speech bubble, a bin
    frame, far = ("box", corner) if np.mean(corners) > .3 else ("circle", far)
    if np.ptp(points[far < .5], 0).max() < 40:
        return frame, bool(np.median(dark[far < .5])), None
    # A thick ring ends further inside
    rings = ((r, dark[(far > r - .05) & (far < r + .05)]) for r in (.75, .72, .69, .66, .63, .6, .57))
    end = next((r for r, ring in rings if ring.any() and ring.mean() < .5), .75)
    belt = (far > end - .2) & (far < end)
    inside = np.where(far < end - .01, np.abs(points - np.median(points[belt], 0)).max(2), 0)
    top = inside.max()
    mark = inside > .5 * top
    if top <= 40 or mark.sum() <= 8:
        return frame, bool(np.median(dark[belt])), None
    ends = np.isin(np.arange(24), way[mark & (far > end - .1)])
    middle = max(abs(np.ptp(a[mark]) / 2 + a[mark].min()) for a in (x, y))
    if np.count_nonzero(ends & ~np.roll(ends, 1)) > 1 or middle > .4:
        return no  # lines from edge to edge or something at one side: part of the symbol, such as in an envelope or a globe
    return frame, bool(np.median(dark[belt])), np.minimum(inside * (280 / top), 255)
