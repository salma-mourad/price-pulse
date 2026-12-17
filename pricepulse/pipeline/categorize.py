"""Catégorisation des produits à partir de leur titre (règles par mots-clés).

Les marketplaces ne renvoient pas la catégorie dans les résultats de recherche :
on la déduit du titre. Les règles sont testées dans l'ordre ; la première
catégorie dont un mot-clé apparaît dans le titre est retenue.
L'ordre compte : « phone case » doit tomber dans Mobile & Accessories avant
que « case » ne soit capté ailleurs, « gaming chair » dans Gaming avant Furniture, etc.
"""
from __future__ import annotations

import re
from functools import lru_cache

OTHER = "Other"

# (catégorie, mots-clés). Les mots-clés sont cherchés comme mots entiers (pluriels en -s/-es acceptés).
RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Electronics - Gaming", (
        "playstation", "ps5", "ps4", "xbox", "nintendo", "switch 2", "gaming", "gamer", "controller",
        "joystick", "steam deck", "video game", "gamepad", "razer",
    )),
    ("Electronics - Wearables", (
        "smartwatch", "smart watch", "fitness tracker", "apple watch", "galaxy watch", "garmin", "fitbit",
        "smart ring", "oura",
    )),
    ("Electronics - Mobile & Accessories", (
        "iphone", "smartphone", "android phone", "phone case", "screen protector", "phone holder",
        "phone mount", "magsafe", "power bank", "phone charger", "cell phone", "galaxy s2", "pixel 9", "pixel 10",
        "unlocked", "selfie stick",
    )),
    ("Electronics - Audio", (
        "headphone", "headphones", "earbud", "earbuds", "earphone", "airpods", "speaker", "soundbar",
        "sound bar", "subwoofer", "turntable", "record player", "amplifier", "headset", "microphone",
    )),
    ("Electronics - Cameras", (
        "camera", "gopro", "dslr", "mirrorless", "lens", "tripod", "webcam", "dash cam", "dashcam",
        "camcorder", "drone", "instax", "polaroid",
    )),
    ("Electronics - TV & Video", (
        "tv", "television", "roku", "fire stick", "firestick", "streaming device", "projector", "chromecast",
        "apple tv", "hdmi", "tv mount", "antenna", "blu-ray", "dvd player",
    )),
    ("Electronics - Smart Home", (
        "smart plug", "echo dot", "alexa", "google home", "nest", "ring doorbell", "video doorbell",
        "security camera", "smart bulb", "smart light", "smart thermostat", "smart lock", "wifi extender",
        "mesh wifi", "router",
    )),
    ("Electronics - Computers", (
        "laptop", "notebook pc", "chromebook", "macbook", "desktop computer", "monitor", "keyboard", "mouse",
        "ssd", "hard drive", "usb flash", "flash drive", "graphics card", "motherboard", "ram", "cpu",
        "processor", "tablet", "ipad", "kindle", "printer", "ink cartridge", "toner", "docking station",
        "usb hub", "computer",
    )),
    ("Musical Instruments", (
        "guitar", "ukulele", "piano", "keyboard piano", "violin", "drum", "drums", "cello", "flute",
        "saxophone", "trumpet", "harmonica", "midi", "guitar strings", "capo", "metronome", "kalimba",
    )),
    ("Books & Media", (
        "book", "paperback", "hardcover", "novel", "audiobook", "vinyl record", "dvd", "cookbook",
        "coloring book", "journal notebook",
    )),
    ("Baby Products", (
        "baby", "infant", "toddler", "newborn", "diaper", "diapers", "stroller", "crib", "pacifier",
        "bassinet", "car seat", "high chair", "nursing", "breast pump", "bottle warmer",
    )),
    ("Toys & Games", (
        "toy", "toys", "lego", "puzzle", "board game", "card game", "doll", "plush", "stuffed animal",
        "action figure", "playset", "kids", "rc car", "building blocks", "nerf", "barbie", "hot wheels",
    )),
    ("Pet Supplies", (
        "dog", "dogs", "cat", "cats", "puppy", "kitten", "pet", "pets", "leash", "litter", "aquarium",
        "bird cage", "chew", "kibble", "flea", "hamster",
    )),
    ("Automotive", (
        "car", "cars", "truck", "vehicle", "automotive", "tire", "tires", "motorcycle", "jump starter",
        "wiper", "car seat cover", "obd2", "windshield", "headlight", "license plate", "engine oil", "rv",
    )),
    ("Beauty & Personal Care", (
        "shampoo", "conditioner", "serum", "moisturizer", "lotion", "cream", "skincare", "skin care",
        "makeup", "mascara", "lipstick", "lip", "foundation", "perfume", "fragrance", "cologne", "eau de",
        "nail", "hair dryer", "hair straightener", "curling", "razor", "shaver", "trimmer", "toothbrush",
        "toothpaste", "deodorant", "sunscreen", "face wash", "cleanser", "eyelash", "beauty", "hair",
    )),
    ("Health & Household", (
        "vitamin", "vitamins", "supplement", "supplements", "probiotic", "protein powder", "collagen",
        "melatonin", "first aid", "thermometer", "blood pressure", "pill", "capsules", "gummies",
        "toilet paper", "paper towels", "laundry detergent", "trash bags", "dish soap", "cleaning",
        "disinfectant", "massage gun", "massager", "heating pad", "knee brace", "humidifier",
    )),
    ("Sports & Outdoors", (
        "yoga", "dumbbell", "dumbbells", "kettlebell", "treadmill", "exercise", "fitness", "workout",
        "resistance bands", "bike", "bicycle", "cycling", "camping", "tent", "sleeping bag", "hiking",
        "backpack", "fishing", "golf", "tennis", "basketball", "soccer", "football", "baseball", "skateboard",
        "scooter", "kayak", "water bottle", "gym", "jump rope", "pickleball", "hunting", "binoculars",
    )),
    ("Clothing & Accessories", (
        "shirt", "t-shirt", "tshirt", "dress", "jeans", "pants", "leggings", "shorts", "hoodie", "sweatshirt",
        "sweater", "jacket", "coat", "socks", "underwear", "bra", "pajama", "pajamas", "shoes", "sneakers",
        "boots", "sandals", "slippers", "hat", "cap", "beanie", "scarf", "gloves", "belt", "wallet", "handbag",
        "purse", "tote", "sunglasses", "watch", "necklace", "bracelet", "earrings", "ring", "jewelry",
        "women's", "men's", "womens", "mens", "swimsuit", "bikini", "skirt", "blouse", "vest",
    )),
    ("Home & Kitchen - Appliances", (
        "air fryer", "blender", "coffee maker", "espresso", "microwave", "toaster", "instant pot",
        "pressure cooker", "slow cooker", "rice cooker", "mixer", "kettle", "juicer", "food processor",
        "vacuum", "robot vacuum", "air purifier", "dehumidifier", "space heater", "fan", "refrigerator",
        "mini fridge", "dishwasher", "washer", "dryer", "ice maker", "waffle maker", "griddle",
    )),
    ("Home & Kitchen - Furniture", (
        "sofa", "couch", "chair", "recliner", "table", "desk", "bed frame", "bed", "mattress", "dresser",
        "nightstand", "bookshelf", "bookcase", "shelf", "shelves", "cabinet", "ottoman", "bench", "stool",
        "futon", "headboard", "wardrobe", "tv stand", "console table", "furniture", "sectional", "loveseat",
    )),
    ("Home & Kitchen - Decor", (
        "decor", "decoration", "wall art", "poster", "canvas", "frame", "picture frame", "mirror", "vase",
        "candle", "candles", "rug", "curtain", "curtains", "pillow", "throw pillow", "blanket", "throw",
        "lamp", "string lights", "artificial plant", "faux", "wreath", "clock", "tapestry", "duvet",
        "comforter", "sheets", "bedding", "towel", "towels",
    )),
    ("Garden & Outdoor", (
        "garden", "gardening", "lawn", "mower", "hose", "sprinkler", "planter", "pot plant", "seeds", "patio",
        "grill", "bbq", "outdoor furniture", "fire pit", "bird feeder", "pruning", "leaf blower", "weed",
        "fertilizer", "solar lights", "pool", "hammock", "gazebo", "umbrella",
    )),
    ("Tools & Home Improvement", (
        "drill", "screwdriver", "wrench", "hammer", "saw", "tool", "tools", "toolbox", "tool set", "socket set",
        "pliers", "tape measure", "level", "ladder", "flashlight", "work light", "faucet", "shower head",
        "light bulb", "led bulb", "extension cord", "power strip", "surge protector", "outlet", "light switch",
        "paint", "sander", "nail gun", "multimeter", "soldering", "smoke detector",
    )),
    ("Office Products", (
        "pen", "pens", "pencil", "pencils", "marker", "markers", "highlighter", "stapler", "paper", "notebook",
        "planner", "sticky notes", "binder", "folder", "envelope", "envelopes", "label maker", "labels",
        "calculator", "whiteboard", "desk organizer", "office", "shredder", "laminator", "tape dispenser",
    )),
]


_WORD = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")


def _stem(word: str) -> str:
    """Singulier approximatif : « headphones » -> « headphone », « boxes » -> « box »."""
    if len(word) > 4 and word.endswith("es") and word[-3] in "sxz":
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _ngrams(text: str, max_n: int = 3) -> set[str]:
    words = [_stem(w) for w in _WORD.findall(text.lower())]
    grams: set[str] = set()
    for n in range(1, max_n + 1):
        for i in range(len(words) - n + 1):
            grams.add(" ".join(words[i:i + n]))
    return grams


_COMPILED = [
    (category, frozenset(" ".join(_stem(w) for w in _WORD.findall(k)) for k in keywords))
    for category, keywords in RULES
]

CATEGORIES = [category for category, _ in RULES] + [OTHER]


@lru_cache(maxsize=200_000)
def categorize(title: str) -> str:
    """Renvoie la catégorie d'un titre de produit, ou « Other »."""
    grams = _ngrams(str(title or ""))
    for category, keywords in _COMPILED:
        if grams & keywords:
            return category
    return OTHER
