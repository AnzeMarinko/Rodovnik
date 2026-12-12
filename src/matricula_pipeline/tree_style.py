"""Fixed, colorable tree emblems and their allowed palette."""

ICONS = {
    "flower": (
        "Roža",
        "M12 9C5 0 2 10 9 12C0 18 10 23 12 15C16 24 24 16 15 "
        "12C24 7 15 0 12 9ZM10 12h4M12 10v4",
    ),
    "tree": ("Drevo", "M12 22v-8M8 22h8M12 2 5 10h3l-5 7h18l-5-7h3Z"),
    "sun": (
        "Sonce",
        "M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM12 1v3m0 16v3M1 "
        "12h3m16 0h3M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2",
    ),
    "smile": (
        "Nasmešek",
        "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM7 9h1m8 0h1M7 14q5 7 10 0",
    ),
    "stars": (
        "Zvezdice",
        "m9 2 2 6 6 2-6 2-2 6-2-6-6-2 6-2ZM19 15l1 3 3 1-3 1-1 3-1-3-3-1 3-1Z",
    ),
    "house": ("Hiša", "m2 11 10-9 10 9M5 9v13h14V9M10 22v-8h4v8"),
    "castle": (
        "Grad",
        "M3 22V4h3v3h3V4h6v3h3V4h3v18ZM9 22v-6a3 3 0 0 1 6 0v6M7 11h1m8 0h1",
    ),
    "horse": ("Konj", "M5 22v-8l4-7V2l5 3 3 1 4 8-4 3-5-5-2 5v5M9 7l5 2m1 1h1"),
    "dove": ("Golob", "M2 12q5 1 7-5l1-5q6 2 6 7l3-1 3 3-4 2q-1 9-12 8l3-4Z"),
    "bull": (
        "Bik",
        "M6 8Q1 8 2 2l6 4m10 2q5 0 4-6l-6 4M6 8l2 12 4 2 4-2 "
        "2-12-6-3ZM8 11h1m6 0h1M10 18h4",
    ),
    "deer": (
        "Jelen",
        "M8 10 5 5V1m0 4L1 3m7 4V3m8 7 3-5V1m0 4 4-2m-7 4V3M7 11l5-3 5 3-2 9-3 2-3-2Z",
    ),
    "rabbit": (
        "Zajec",
        "M8 12C0 0 9-3 11 10M13 10c2-13 11-10 3 2M18 16a6 6 0 1 "
        "1-12 0 6 6 0 0 1 12 0ZM9 15h1m4 0h1m-4 4h2",
    ),
    "cat": (
        "Mačka",
        "M4 12V3l6 4h4l6-4v9q3 10-8 10T4 12ZM7 13h2m6 0h2m-6 4h2M1 17l6 1m10 0 6-1",
    ),
    "dog": (
        "Pes",
        "M7 7 3 3 1 13l5 2m11-8 4-4 2 10-5 2M7 7q5-4 10 0l1 "
        "10-6 5-6-5ZM8 11h1m6 0h1m-6 5h4",
    ),
    "butterfly": (
        "Metulj",
        "M12 8C1-6-2 15 10 13C0 24 12 25 12 15c0 10 12 9 2-2C26 "
        "15 23-6 12 8ZM12 7v11m0-11L9 3m3 4 3-4",
    ),
    "bird": ("Ptica", "M3 14q0-9 10-5 0-9 7-5l3 3-4 2q3 13-13 12l-4 2 2-6Z"),
    "leaf": ("List", "M3 21C-2 2 15 5 21 2c1 16-6 20-18 19ZM3 21 17 7M7 17v-6m4 2h6"),
    "heart": ("Srce", "M12 21 3 12C-3 3 8-2 12 6c4-8 15-3 9 6Z"),
    "star": ("Zvezda", "m12 2 3 6 7 1-5 5 1 8-6-4-6 4 1-8-5-5 7-1Z"),
    "mountain": ("Gora", "m1 22 9-19 5 10 3-6 5 15ZM7 10l3 2 3-2"),
    "waves": (
        "Valovi",
        "M2 6q3-4 7 0t7 0 7 0M2 12q3-4 7 0t7 0 7 0M2 18q3-4 7 0t7 0 7 0",
    ),
    "diamonds": (
        "Rombi",
        "m12 2 5 5-5 5-5-5Zm0 10 5 5-5 5-5-5ZM2 12l3-3 3 3-3 3Zm14 0 3-3 3 3-3 3Z",
    ),
    "rosette": (
        "Rozeta",
        "M12 2c4 7 10 1 7 8 7 4 0 6-2 8-1 7-7 1-10 "
        "2-7-2-1-8-5-11 0-7 7-1 10-7ZM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z",
    ),
    "spiral": ("Spirala", "M12 12c-4-4-8 4-2 6 9 3 14-10 5-14C2-2-5 18 7 22"),
}
COLORS = {
    "green": ("Zelena", "#32745b"),
    "blue": ("Modra", "#326da8"),
    "purple": ("Vijolična", "#8257a3"),
    "pink": ("Rožnata", "#be527e"),
    "red": ("Rdeča", "#b94b45"),
    "orange": ("Oranžna", "#b66a24"),
    "gold": ("Zlata", "#96751b"),
    "slate": ("Siva", "#596575"),
}


def validate_style(icon: str, color: str) -> None:
    if icon not in ICONS or color not in COLORS:
        raise ValueError("Izberi veljavno ikono in barvo drevesa.")
