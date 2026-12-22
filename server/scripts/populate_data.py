import logging
import time
from typing import List, Tuple

import requests

from app.enums.category import Category
from app.enums.size import Size
from app.models import product, transaction, transactionProduct, user  # noqa: F401
from app.models.product import Product
from app.recommender import invalidate_recommendation_caches
from app.utils import redis as redis_utils, s3 as s3_utils
from app.utils.database import Base, SessionLocal, engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("populate_data")

ALL_SIZES = [Size.SMALL, Size.MEDIUM, Size.LARGE, Size.EXTRA_LARGE]
STD_SIZES = [Size.SMALL, Size.MEDIUM, Size.LARGE]
LARGE_SIZES = [Size.MEDIUM, Size.LARGE, Size.EXTRA_LARGE]
CDN = "https://cdn.shopify.com/s/files/1/0650/8629/2227/files"

# Verified base images uploaded once to MinIO and mapped cleanly by sock style family
IMAGE_SOURCES = {
    "products/casual-cotton-socks.jpg": f"{CDN}/Bergen-2.jpg?v=1760382293",
    "products/winter-wool-socks.jpg": f"{CDN}/Bjorn-1.jpg?v=1760382314",
    "products/formal-dress-socks.jpg": f"{CDN}/NS_-_Dress_-_Black_-_3_-_Product_Photo.jpg?v=1761811216",
    "products/athletic-performance-socks.jpg": f"{CDN}/UPD_-_NS_-_Hiking_-_Black_-_Single_-_Product_Photo.jpg?v=1761999149",
    "products/casual-linen-socks.jpg": f"{CDN}/Ida-1.jpg?v=1760382341",
    "products/winter-cashmere-socks.jpg": f"{CDN}/Sofia-1.jpg?v=1760382376",
    "products/formal-knee-high-socks.jpg": f"{CDN}/CHARCOALKHEMB-All_Photoshop_1.jpg?v=1733474582",
    "products/sports-crew-socks.jpg": f"{CDN}/NS_-_Hiking_-_Blue_-_Single_-_Product_Photo.jpg?v=1761999231",
    "products/casual-loafer-socks.jpg": f"{CDN}/NS_-_Hiking_-_Low_Cut_-_Grey_-_Single_-_Product_Photo.jpg?v=1761999196",
    "products/winter-thermal-tights.jpg": f"{CDN}/CHARCOAL_OTK_-_All_Photoshop_1.jpg?v=1733474622",
    "products/formal-argyle-socks.jpg": f"{CDN}/NS_-_Dress_-_Earth_Patterns_-_Product_Photo.jpg?v=1761999053",
    "products/sports-ankle-socks.jpg": f"{CDN}/NS_-_Hiking_-_Low_Cut_-_Black_-_Single_-_Product_Photo.jpg?v=1761999166",
}

# Tuple format: (name, description, price, in_stock, category, sizes, image_key, tags)
ProductSeed = Tuple[str, str, float, bool, Category, List[Size], str, List[str]]

BASE_PRODUCTS: List[ProductSeed] = [
    (
        "Casual Cotton Socks",
        "Comfortable cotton socks for everyday wear.",
        9.99,
        True,
        Category.CASUAL,
        ALL_SIZES,
        "products/casual-cotton-socks.jpg",
        ["cotton", "crew", "solid", "earth-tones", "everyday", "breathable", "all-season"],
    ),
    (
        "Winter Wool Socks",
        "Warm and cozy wool socks for cold weather.",
        14.99,
        True,
        Category.WINTER,
        ALL_SIZES,
        "products/winter-wool-socks.jpg",
        ["merino-wool", "crew", "ribbed", "earth-tones", "lounging", "thermal", "cushioned", "winter"],
    ),
    (
        "Formal Dress Socks",
        "Elegant dress socks for formal occasions.",
        12.99,
        True,
        Category.FORMAL,
        STD_SIZES,
        "products/formal-dress-socks.jpg",
        ["cotton", "mid-calf", "solid", "black", "office", "seamless-toe", "all-season"],
    ),
    (
        "Athletic Performance Socks",
        "Moisture-wicking socks for sports and exercise.",
        16.99,
        True,
        Category.SPORTS,
        ALL_SIZES,
        "products/athletic-performance-socks.jpg",
        ["nylon-blend", "quarter", "solid", "black", "gym", "moisture-wicking", "arch-support", "all-season"],
    ),
    (
        "Casual Linen Socks",
        "Lightweight and breathable socks for warm weather.",
        12.99,
        True,
        Category.CASUAL,
        ALL_SIZES,
        "products/casual-linen-socks.jpg",
        ["linen", "crew", "heathered", "earth-tones", "everyday", "breathable", "summer"],
    ),
    (
        "Winter Cashmere Socks",
        "Luxuriously soft and warm socks for ultimate comfort.",
        29.99,
        True,
        Category.WINTER,
        STD_SIZES,
        "products/winter-cashmere-socks.jpg",
        ["cashmere", "crew", "ribbed", "pastel", "lounging", "thermal", "seamless-toe", "winter"],
    ),
    (
        "Formal Knee-High Socks",
        "Professional and elegant socks for formal attire.",
        15.99,
        False,
        Category.FORMAL,
        STD_SIZES,
        "products/formal-knee-high-socks.jpg",
        ["cotton", "knee-high", "ribbed", "charcoal", "office", "seamless-toe", "all-season"],
    ),
    (
        "Sports Crew Socks",
        "Supportive and comfortable crew-length socks for various sports.",
        14.99,
        True,
        Category.SPORTS,
        ALL_SIZES,
        "products/sports-crew-socks.jpg",
        ["nylon-blend", "crew", "colorblock", "navy", "hiking", "cushioned", "arch-support", "all-season"],
    ),
    (
        "Casual Loafer Socks",
        "Low-cut socks perfect for loafers and boat shoes.",
        8.99,
        True,
        Category.CASUAL,
        STD_SIZES,
        "products/casual-loafer-socks.jpg",
        ["cotton", "no-show", "solid", "charcoal", "everyday", "breathable", "anti-blister", "summer"],
    ),
    (
        "Winter Thermal Tights",
        "Warm and insulating tights for extreme cold weather.",
        19.99,
        False,
        Category.WINTER,
        STD_SIZES,
        "products/winter-thermal-tights.jpg",
        ["merino-wool", "over-the-calf", "solid", "charcoal", "ski-snow", "thermal", "winter"],
    ),
    (
        "Formal Argyle Socks",
        "Classic and stylish argyle socks for formal occasions.",
        17.99,
        True,
        Category.FORMAL,
        STD_SIZES,
        "products/formal-argyle-socks.jpg",
        ["cotton", "mid-calf", "argyle", "earth-tones", "office", "seamless-toe", "transitional"],
    ),
    (
        "Sports Ankle Socks",
        "Low-cut socks ideal for running and other athletic activities.",
        9.99,
        False,
        Category.SPORTS,
        ALL_SIZES,
        "products/sports-ankle-socks.jpg",
        ["nylon-blend", "ankle", "solid", "black", "running", "moisture-wicking", "anti-blister", "summer"],
    ),
]


def _build_extended_catalog() -> List[ProductSeed]:
    """Generate 138 domain-consistent, accurately tagged socks (150 total with BASE_PRODUCTS)."""
    products: List[ProductSeed] = list(BASE_PRODUCTS)

    # ------------------------------------------------------------------
    # CASUAL (+35 -> 38 total)
    # ------------------------------------------------------------------
    casual_specs = [
        # (name, desc, price, in_stock, sizes, img, tags)
        ("Organic Cotton Ribbed Crew", "Soft organic cotton crew socks with classic vertical ribbing.", 11.99, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "ribbed", "white", "everyday", "breathable", "all-season"]),
        ("Sunset Striped Weekend Crew", "Retro multi-stripe cotton crew socks built for laid-back weekends.", 12.49, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "striped", "bright-bold", "everyday", "cushioned", "all-season"]),
        ("Bamboo Cloud Everyday Crew", "Silky bamboo-blend crew socks that stay cool and soft all day.", 14.99, True, ALL_SIZES, "products/casual-linen-socks.jpg",
         ["bamboo", "crew", "solid", "pastel", "everyday", "breathable", "seamless-toe", "all-season"]),
        ("Coastal Linen Ankle Socks", "Airy linen-cotton ankle socks tailored for warm coastal days.", 11.49, True, STD_SIZES, "products/casual-linen-socks.jpg",
         ["linen", "ankle", "heathered", "earth-tones", "everyday", "breathable", "summer"]),
        ("Invisible Grip No-Show Socks", "Ultra-low sneaker socks with silicone heel grip to prevent slipping.", 9.49, True, ALL_SIZES, "products/casual-loafer-socks.jpg",
         ["cotton", "no-show", "solid", "black", "everyday", "anti-blister", "breathable", "summer"]),
        ("Pastel Cloud No-Show Trio", "Soft pastel no-show cotton socks for canvas sneakers and flats.", 10.99, True, STD_SIZES, "products/casual-loafer-socks.jpg",
         ["cotton", "no-show", "solid", "pastel", "everyday", "breathable", "summer"]),
        ("Heathered Oatmeal Quarter Socks", "Plush heathered cotton quarter socks for crisp morning walks.", 10.49, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "quarter", "heathered", "earth-tones", "everyday", "cushioned", "transitional"]),
        ("Espresso Bean Novelty Crew", "Playful coffee-themed novelty socks woven from combed cotton.", 13.99, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "novelty", "earth-tones", "everyday", "seamless-toe", "all-season"]),
        ("Midnight Sushi Novelty Socks", "Quirky sushi-print statement socks for casual outfits and gifts.", 14.49, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "novelty", "multicolor", "everyday", "breathable", "all-season"]),
        ("Botanical Leaf Print Crew", "Nature-inspired leaf pattern cotton socks with soft arch band.", 13.49, True, STD_SIZES, "products/casual-linen-socks.jpg",
         ["cotton", "crew", "novelty", "earth-tones", "everyday", "arch-support", "transitional"]),
        ("Retro Varsity Striped Crew", "Throwback double-stripe athletic-inspired casual crew socks.", 11.99, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "striped", "white", "everyday", "cushioned", "all-season"]),
        ("Bamboo Breathable Ankle Socks", "Featherweight bamboo ankle socks for effortless summer comfort.", 12.99, True, ALL_SIZES, "products/casual-loafer-socks.jpg",
         ["bamboo", "ankle", "solid", "white", "everyday", "breathable", "moisture-wicking", "summer"]),
        ("Colorblock Studio Crew Socks", "Bold geometric colorblock socks crafted from heavyweight combed cotton.", 13.99, True, LARGE_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "colorblock", "bright-bold", "everyday", "cushioned", "transitional"]),
        ("Charcoal Waffle Lounge Crew", "Textured waffle-knit cotton socks designed for relaxed evenings at home.", 12.99, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "ribbed", "charcoal", "lounging", "cushioned", "transitional"]),
        ("Polka Dot Playful Ankle Socks", "Cheerful polka-dot ankle socks with seamless toe comfort.", 10.99, True, STD_SIZES, "products/casual-loafer-socks.jpg",
         ["cotton", "ankle", "polka-dot", "multicolor", "everyday", "seamless-toe", "summer"]),
        ("Traveler Bamboo Compression Crew", "Mild-compression bamboo crew socks to keep feet fresh on long flights.", 18.99, True, ALL_SIZES, "products/casual-linen-socks.jpg",
         ["bamboo", "crew", "solid", "navy", "travel", "compression", "breathable", "all-season"]),
        ("Everyday Jet Black Quarter", "Minimalist black cotton quarter socks built for daily rotation.", 8.99, True, ALL_SIZES, "products/casual-loafer-socks.jpg",
         ["cotton", "quarter", "solid", "black", "everyday", "breathable", "all-season"]),
        ("Breezy Linen Boat-Shoe Liner", "Ultra-thin linen liner socks hidden cleanly inside loafers and espadrilles.", 11.99, True, STD_SIZES, "products/casual-loafer-socks.jpg",
         ["linen", "no-show", "heathered", "navy", "everyday", "breathable", "summer"]),
        ("Geometric Mosaic Cotton Crew", "Modern geometric mosaic pattern on soft combed cotton.", 13.49, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "geometric", "multicolor", "everyday", "seamless-toe", "all-season"]),
        ("Cloud Terry House Socks", "Plush terry-lined cotton lounge socks for slow Sunday mornings.", 14.99, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "heathered", "pastel", "lounging", "cushioned", "transitional"]),
        ("Merino Everyday Light Crew", "Fine-gauge merino wool crew socks that regulate temperature year-round.", 19.99, True, ALL_SIZES, "products/casual-linen-socks.jpg",
         ["merino-wool", "crew", "heathered", "charcoal", "everyday", "breathable", "all-season"]),
        ("Nautical Navy Striped Crew", "Crisp maritime-striped cotton crew socks with reinforced heel.", 11.49, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "striped", "navy", "everyday", "breathable", "transitional"]),
        ("Avocado Toast Novelty Crew", "Fun brunch-themed cotton novelty socks with vibrant knit detail.", 13.99, False, STD_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "novelty", "bright-bold", "everyday", "all-season"]),
        ("Minimalist Slate Bamboo Crew", "Sleek charcoal-slate bamboo crew socks with ultra-smooth toe seam.", 14.49, True, LARGE_SIZES, "products/casual-linen-socks.jpg",
         ["bamboo", "crew", "solid", "charcoal", "everyday", "seamless-toe", "breathable", "all-season"]),
        ("Desert Sand Slub Cotton Crew", "Relaxed slub-knit cotton socks in warm desert earth tones.", 12.99, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "heathered", "earth-tones", "everyday", "transitional"]),
        ("Rainbow Prism Striped Ankle", "Bright multicolor striped ankle socks that add pop to neutral sneakers.", 10.49, True, STD_SIZES, "products/casual-loafer-socks.jpg",
         ["cotton", "ankle", "striped", "multicolor", "everyday", "breathable", "summer"]),
        ("Bamboo No-Show Comfort Liner", "Odor-resistant bamboo no-show liners with stay-put heel silicone.", 11.99, True, ALL_SIZES, "products/casual-loafer-socks.jpg",
         ["bamboo", "no-show", "solid", "white", "everyday", "breathable", "anti-blister", "summer"]),
        ("Long-Haul Flight Merino Crew", "Breathable merino-nylon travel socks that resist odor across multi-day trips.", 21.99, True, ALL_SIZES, "products/casual-linen-socks.jpg",
         ["merino-wool", "crew", "ribbed", "navy", "travel", "breathable", "arch-support", "all-season"]),
        ("Cosmic Galaxy Novelty Crew", "Starry space-print cotton crew socks with vivid multicolor details.", 14.49, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "novelty", "multicolor", "everyday", "cushioned", "all-season"]),
        ("Soft Sage Ribbed Quarter", "Calm sage-pastel ribbed cotton quarter socks for everyday errands.", 10.99, True, STD_SIZES, "products/casual-linen-socks.jpg",
         ["cotton", "quarter", "ribbed", "pastel", "everyday", "breathable", "transitional"]),
        ("Linen Blend Summer Crew", "Lightweight linen-cotton crew socks that keep ankles breezy in July.", 13.49, True, ALL_SIZES, "products/casual-linen-socks.jpg",
         ["linen", "crew", "solid", "white", "everyday", "breathable", "summer"]),
        ("Cushioned Everyday White Crew", "Classic cushioned white cotton crew socks with supportive midfoot band.", 9.99, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "solid", "white", "everyday", "cushioned", "arch-support", "all-season"]),
        ("Retro Checkerboard Skate Crew", "Bold black-and-white geometric checkerboard crew socks with padded sole.", 13.99, True, LARGE_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "crew", "geometric", "black", "everyday", "cushioned", "all-season"]),
        ("Weekend Alpaca Blend Lounge", "Cloud-soft alpaca-cotton blend socks for cozy casual wear.", 18.49, False, STD_SIZES, "products/casual-linen-socks.jpg",
         ["alpaca", "crew", "heathered", "earth-tones", "lounging", "cushioned", "transitional"]),
        ("Terracotta Colorblock Quarter", "Warm earth-tone colorblock cotton quarter socks for autumn layering.", 11.99, True, ALL_SIZES, "products/casual-cotton-socks.jpg",
         ["cotton", "quarter", "colorblock", "earth-tones", "everyday", "transitional"]),
    ]
    for name, desc, price, in_stock, sizes, img, tags in casual_specs:
        products.append((name, desc, price, in_stock, Category.CASUAL, sizes, img, tags))

    # ------------------------------------------------------------------
    # SPORTS (+35 -> 38 total)
    # ------------------------------------------------------------------
    sports_specs = [
        ("Marathon Pro Anti-Blister Ankle", "Targeted heel-tab running socks engineered to eliminate friction on long runs.", 16.49, True, ALL_SIZES, "products/sports-ankle-socks.jpg",
         ["nylon-blend", "ankle", "colorblock", "bright-bold", "running", "anti-blister", "moisture-wicking", "summer"]),
        ("Zero-Friction Tempo No-Show", "Featherlight no-show race socks with mesh ventilation zones.", 14.99, True, STD_SIZES, "products/sports-ankle-socks.jpg",
         ["nylon-blend", "no-show", "solid", "white", "running", "breathable", "anti-blister", "summer"]),
        ("TrailBlazer Merino Hiking Crew", "Full-cushion merino wool trail socks built for rugged mountain miles.", 22.99, True, ALL_SIZES, "products/sports-crew-socks.jpg",
         ["merino-wool", "crew", "heathered", "earth-tones", "hiking", "cushioned", "anti-blister", "all-season"]),
        ("Alpine Ridge Hiking Quarter", "Breathable merino quarter-height socks for summer day hikes.", 19.99, True, ALL_SIZES, "products/sports-crew-socks.jpg",
         ["merino-wool", "quarter", "colorblock", "navy", "hiking", "moisture-wicking", "arch-support", "transitional"]),
        ("Peloton Aero Cycling Mid-Calf", "Sleek compressive mid-calf cycling socks with ultra-thin sole feel.", 18.49, True, LARGE_SIZES, "products/athletic-performance-socks.jpg",
         ["nylon-blend", "mid-calf", "striped", "bright-bold", "cycling", "breathable", "moisture-wicking", "summer"]),
        ("Velo Pro White Cycling Crew", "Classic pro-peloton white cycling socks with high-ventilation knit.", 17.99, True, ALL_SIZES, "products/sports-crew-socks.jpg",
         ["nylon-blend", "crew", "solid", "white", "cycling", "breathable", "arch-support", "summer"]),
        ("Graduated Recovery Compression OTC", "20-30 mmHg graduated compression over-the-calf socks for post-run recovery.", 26.99, True, ALL_SIZES, "products/athletic-performance-socks.jpg",
         ["compression-spandex", "over-the-calf", "solid", "black", "running", "compression", "arch-support", "all-season"]),
        ("Endurance Calf Compression Sleeve Sock", "Zoned compression marathon socks that reduce calf vibration and fatigue.", 24.99, True, LARGE_SIZES, "products/sports-crew-socks.jpg",
         ["compression-spandex", "over-the-calf", "colorblock", "navy", "running", "compression", "moisture-wicking", "all-season"]),
        ("CrossFit Cushioned Gym Crew", "Reinforced impact-absorbing gym crew socks for heavy lifts and box jumps.", 15.99, True, ALL_SIZES, "products/athletic-performance-socks.jpg",
         ["cotton", "crew", "striped", "black", "gym", "cushioned", "arch-support", "all-season"]),
        ("HIIT Breathable Training Quarter", "Quick-dry nylon-spandex quarter socks designed for high-intensity studio classes.", 13.99, True, STD_SIZES, "products/sports-ankle-socks.jpg",
         ["nylon-blend", "quarter", "solid", "charcoal", "gym", "moisture-wicking", "breathable", "all-season"]),
        ("Court Ace Tennis Crew", "Plush-sole tennis crew socks with dual-zone arch lockdown for lateral cuts.", 16.99, True, ALL_SIZES, "products/sports-crew-socks.jpg",
         ["cotton", "crew", "striped", "white", "gym", "cushioned", "arch-support", "all-season"]),
        ("Sprint Carbon-Weave Ankle", "Ultralight speedwork ankle socks with anatomical left-right fit.", 15.49, True, ALL_SIZES, "products/sports-ankle-socks.jpg",
         ["nylon-blend", "ankle", "geometric", "bright-bold", "running", "moisture-wicking", "seamless-toe", "summer"]),
        ("Backcountry Heavy Trail Crew", "High-density merino expedition hiking socks built for heavy packs.", 25.99, True, LARGE_SIZES, "products/sports-crew-socks.jpg",
         ["merino-wool", "crew", "ribbed", "charcoal", "hiking", "cushioned", "thermal", "transitional"]),
        ("Ultra-Trail Cushion Quarter", "Debris-blocking quarter running socks with plush forefoot padding.", 18.99, True, ALL_SIZES, "products/athletic-performance-socks.jpg",
         ["merino-wool", "quarter", "colorblock", "earth-tones", "running", "anti-blister", "cushioned", "all-season"]),
        ("Neon Reflective Night-Run Ankle", "High-visibility bold running socks with breathable mesh top.", 14.99, True, ALL_SIZES, "products/sports-ankle-socks.jpg",
         ["nylon-blend", "ankle", "solid", "bright-bold", "running", "breathable", "moisture-wicking", "all-season"]),
        ("Studio Pilates Grip No-Show", "Low-profile bamboo-blend workout socks with seamless arch hug.", 13.49, True, STD_SIZES, "products/sports-ankle-socks.jpg",
         ["bamboo", "no-show", "solid", "pastel", "gym", "breathable", "seamless-toe", "all-season"]),
        ("Gravel Grinder Merino Cycling", "Durable merino-nylon cycling socks built for dusty gravel centuries.", 20.99, True, ALL_SIZES, "products/sports-crew-socks.jpg",
         ["merino-wool", "mid-calf", "striped", "earth-tones", "cycling", "moisture-wicking", "anti-blister", "transitional"]),
        ("PowerLifter Dead-Lift Knee-High", "Shin-protecting high-density knee-high socks for barbell training.", 19.49, True, LARGE_SIZES, "products/athletic-performance-socks.jpg",
         ["cotton", "knee-high", "solid", "black", "gym", "compression", "cushioned", "all-season"]),
        ("5K Everyday Cushioned Ankle", "Dependable cushioned running ankle socks for daily road miles.", 12.99, True, ALL_SIZES, "products/sports-ankle-socks.jpg",
         ["nylon-blend", "ankle", "heathered", "navy", "running", "cushioned", "moisture-wicking", "all-season"]),
        ("Hoops Pro Impact Crew", "Maximum-cushion basketball crew socks with locked-in ankle padding.", 17.49, True, LARGE_SIZES, "products/sports-crew-socks.jpg",
         ["nylon-blend", "crew", "colorblock", "black", "gym", "cushioned", "arch-support", "all-season"]),
        ("Triathlon Quick-Dry No-Show", "Drainage-mesh no-show socks built for fast sockless-feel transitions.", 16.99, False, STD_SIZES, "products/sports-ankle-socks.jpg",
         ["nylon-blend", "no-show", "colorblock", "bright-bold", "running", "moisture-wicking", "anti-blister", "summer"]),
        ("Summit Scrambler Mid-Calf", "Protective merino mid-calf hiking socks with reinforced toe box.", 23.49, True, ALL_SIZES, "products/sports-crew-socks.jpg",
         ["merino-wool", "mid-calf", "geometric", "navy", "hiking", "anti-blister", "arch-support", "transitional"]),
        ("Compression Arch-Lock Quarter", "Targeted plantar arch compression socks for high-impact training.", 17.99, True, ALL_SIZES, "products/athletic-performance-socks.jpg",
         ["compression-spandex", "quarter", "solid", "charcoal", "running", "compression", "arch-support", "all-season"]),
        ("Summer Trail Ventilated Ankle", "Open-mesh hiking and trail-running socks for scorching desert routes.", 15.99, True, ALL_SIZES, "products/sports-ankle-socks.jpg",
         ["nylon-blend", "ankle", "heathered", "earth-tones", "hiking", "breathable", "moisture-wicking", "summer"]),
        ("Bamboo Active Odor-Control Crew", "Naturally fresh bamboo-nylon training socks for daily gym sessions.", 14.49, True, ALL_SIZES, "products/athletic-performance-socks.jpg",
         ["bamboo", "crew", "solid", "navy", "gym", "breathable", "moisture-wicking", "all-season"]),
        ("Cold-Weather Merino Run Crew", "Warm yet breathable merino running socks for frosty dawn workouts.", 21.49, True, ALL_SIZES, "products/sports-crew-socks.jpg",
         ["merino-wool", "crew", "striped", "charcoal", "running", "thermal", "moisture-wicking", "winter"]),
        ("Touring Aero Geometric Cycling", "Eye-catching geometric cycling socks with featherlight moisture transfer.", 18.99, True, ALL_SIZES, "products/sports-crew-socks.jpg",
         ["nylon-blend", "mid-calf", "geometric", "multicolor", "cycling", "breathable", "seamless-toe", "summer"]),
        ("Gym Essentials 3-Zone Quarter", "Versatile white training quarter socks with breathable instep mesh.", 11.99, True, ALL_SIZES, "products/sports-ankle-socks.jpg",
         ["cotton", "quarter", "solid", "white", "gym", "arch-support", "breathable", "all-season"]),
        ("Marathon Blister-Shield Crew", "Double-layer anti-blister running crew socks for 26.2-mile comfort.", 19.99, True, ALL_SIZES, "products/athletic-performance-socks.jpg",
         ["nylon-blend", "crew", "colorblock", "navy", "running", "anti-blister", "seamless-toe", "all-season"]),
        ("Travel & Sport Compression Crew", "Dynamic recovery crew socks combining light compression with cushioned heel.", 21.99, True, ALL_SIZES, "products/athletic-performance-socks.jpg",
         ["compression-spandex", "crew", "ribbed", "black", "travel", "compression", "cushioned", "all-season"]),
        ("Bouldering Abrasion-Guard Crew", "Durable nylon-reinforced crew socks tailored for climbers and hikers.", 17.99, False, LARGE_SIZES, "products/sports-crew-socks.jpg",
         ["nylon-blend", "crew", "heathered", "earth-tones", "hiking", "cushioned", "all-season"]),
        ("Track Spike Feather No-Show", "Minimal-bulk race-day no-show socks for track intervals.", 13.99, True, STD_SIZES, "products/sports-ankle-socks.jpg",
         ["nylon-blend", "no-show", "solid", "bright-bold", "running", "breathable", "seamless-toe", "summer"]),
        ("All-Terrain Merino Ankle", "Odor-resistant merino ankle socks bridging trail hikes and road runs.", 18.49, True, ALL_SIZES, "products/sports-ankle-socks.jpg",
         ["merino-wool", "ankle", "heathered", "charcoal", "hiking", "moisture-wicking", "anti-blister", "all-season"]),
        ("Indoor Spin Breathable Quarter", "Sweat-wicking cycling quarter socks built for intense indoor spin classes.", 14.99, True, ALL_SIZES, "products/sports-ankle-socks.jpg",
         ["nylon-blend", "quarter", "striped", "black", "cycling", "moisture-wicking", "breathable", "all-season"]),
        ("Endurance Hiker Cushion Over-Calf", "Tall cushioned hiking socks that guard shins from brush and boot rub.", 24.49, True, LARGE_SIZES, "products/sports-crew-socks.jpg",
         ["merino-wool", "over-the-calf", "heathered", "navy", "hiking", "cushioned", "anti-blister", "transitional"]),
    ]
    for name, desc, price, in_stock, sizes, img, tags in sports_specs:
        products.append((name, desc, price, in_stock, Category.SPORTS, sizes, img, tags))

    # ------------------------------------------------------------------
    # WINTER (+34 -> 37 total)
    # ------------------------------------------------------------------
    winter_specs = [
        ("Nordic Fair-Isle Merino Crew", "Traditional Scandinavian Fair-Isle merino wool socks for snowy mornings.", 22.99, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "crew", "fair-isle", "navy", "lounging", "thermal", "cushioned", "winter"]),
        ("Alpine Ski Pro Over-the-Calf", "Targeted shin-cushion ski socks woven with warm merino and compression fit.", 27.99, True, ALL_SIZES, "products/winter-thermal-tights.jpg",
         ["merino-wool", "over-the-calf", "colorblock", "navy", "ski-snow", "thermal", "compression", "winter"]),
        ("Glacier Snowboard Cushion OTC", "Heavy-cushion over-the-calf snowboard socks with arch lock and seamless toe.", 26.49, True, LARGE_SIZES, "products/winter-thermal-tights.jpg",
         ["merino-wool", "over-the-calf", "geometric", "black", "ski-snow", "cushioned", "arch-support", "winter"]),
        ("Fireside Pure Cashmere Bed Socks", "Indulgent 100% cashmere rib-knit socks crafted for fireside relaxation.", 39.99, True, STD_SIZES, "products/winter-cashmere-socks.jpg",
         ["cashmere", "crew", "ribbed", "pastel", "lounging", "thermal", "seamless-toe", "winter"]),
        ("Andean Alpaca Cabin Crew", "Ultra-insulating brushed alpaca wool socks softer and warmer than sheep wool.", 26.99, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["alpaca", "crew", "heathered", "earth-tones", "lounging", "thermal", "cushioned", "winter"]),
        ("Arctic Expedition Heavy Boot Sock", "Sub-zero heavyweight merino boot socks engineered for polar cold.", 28.99, True, LARGE_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "mid-calf", "ribbed", "charcoal", "hiking", "thermal", "cushioned", "winter"]),
        ("Oslo Heritage Fair-Isle Mid-Calf", "Cozy crimson-and-cream Fair-Isle wool socks for chalet weekends.", 23.99, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "mid-calf", "fair-isle", "multicolor", "lounging", "thermal", "winter"]),
        ("Cashmere Charcoal Luxe Crew", "Refined charcoal cashmere socks warm enough for winter boots or sofa nights.", 34.99, True, STD_SIZES, "products/winter-cashmere-socks.jpg",
         ["cashmere", "crew", "solid", "charcoal", "lounging", "thermal", "winter"]),
        ("Powder Day Compression Ski Sock", "Precision-fit merino compression ski socks for zero boot-bunching.", 29.49, True, ALL_SIZES, "products/winter-thermal-tights.jpg",
         ["compression-spandex", "over-the-calf", "striped", "bright-bold", "ski-snow", "compression", "thermal", "winter"]),
        ("Sherpa Fleece-Lined Cabin Crew", "Plush thermal-lined lounge socks that lock in warmth on hardwood floors.", 18.99, True, ALL_SIZES, "products/winter-cashmere-socks.jpg",
         ["alpaca", "crew", "fair-isle", "earth-tones", "lounging", "thermal", "cushioned", "winter"]),
        ("Tundra Merino Boot Crew", "Thick cushioned merino socks designed specifically for leather winter boots.", 21.49, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "crew", "heathered", "earth-tones", "everyday", "thermal", "cushioned", "winter"]),
        ("Snowshoe Thermal Knee-High", "Full-coverage thermal knee-high wool socks for deep-snow backcountry treks.", 27.49, True, STD_SIZES, "products/winter-thermal-tights.jpg",
         ["merino-wool", "knee-high", "ribbed", "navy", "ski-snow", "thermal", "anti-blister", "winter"]),
        ("Highland Alpaca Ribbed Mid-Calf", "Naturally hollow-fiber alpaca socks providing featherweight thermal insulation.", 25.49, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["alpaca", "mid-calf", "ribbed", "charcoal", "everyday", "thermal", "breathable", "winter"]),
        ("Chalet Striped Wool Crew", "Warm striped merino crew socks inspired by classic alpine blankets.", 19.99, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "crew", "striped", "multicolor", "everyday", "thermal", "winter"]),
        ("Ivory Cashmere Ribbed Knee-High", "Sumptuous ivory cashmere knee-high socks for cold-weather luxury.", 42.99, True, STD_SIZES, "products/winter-cashmere-socks.jpg",
         ["cashmere", "knee-high", "ribbed", "white", "lounging", "thermal", "winter"]),
        ("Backcountry Touring Merino OTC", "Moisture-managing merino touring socks built for steep uphill ski skins.", 28.49, True, ALL_SIZES, "products/winter-thermal-tights.jpg",
         ["merino-wool", "over-the-calf", "colorblock", "charcoal", "ski-snow", "moisture-wicking", "thermal", "winter"]),
        ("Frostbite Guard Thermal Crew", "Dense terry-loop wool crew socks delivering maximum heat retention.", 20.99, True, LARGE_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "crew", "solid", "black", "everyday", "thermal", "cushioned", "winter"]),
        ("Nordic Snowflake Novelty Wool", "Festive snowflake-knit merino blend socks ideal for winter gifting.", 18.49, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "crew", "novelty", "navy", "lounging", "thermal", "winter"]),
        ("Heathered Espresso Alpaca Crew", "Rich earth-tone alpaca blend socks with reinforced arch and heel.", 24.99, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["alpaca", "crew", "heathered", "earth-tones", "hiking", "thermal", "arch-support", "winter"]),
        ("Cashmere Travel Lounge Socks", "Packable ultra-soft cashmere socks that turn red-eye flights into first class.", 36.99, True, STD_SIZES, "products/winter-cashmere-socks.jpg",
         ["cashmere", "crew", "heathered", "navy", "travel", "thermal", "seamless-toe", "winter"]),
        ("Winter Commuter Thin Merino", "Warm fine-knit merino crew socks sleek enough to fit inside everyday shoes.", 19.49, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "crew", "solid", "charcoal", "everyday", "thermal", "breathable", "winter"]),
        ("Glacier Peak Heavy Hiking Crew", "Winter trail hiking socks with blister-blocking merino cushion.", 24.99, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "crew", "colorblock", "earth-tones", "hiking", "thermal", "anti-blister", "winter"]),
        ("Midnight Navy Cashmere Crew", "Deep navy cashmere-wool blend socks offering plush warmth without bulk.", 32.99, True, ALL_SIZES, "products/winter-cashmere-socks.jpg",
         ["cashmere", "crew", "solid", "navy", "lounging", "thermal", "winter"]),
        ("Fireside Fair-Isle Alpaca Crew", "Bold multicolor Fair-Isle knit in buttery-soft alpaca wool.", 27.99, False, STD_SIZES, "products/winter-wool-socks.jpg",
         ["alpaca", "crew", "fair-isle", "multicolor", "lounging", "thermal", "winter"]),
        ("Ice-Rink Thermal Quarter Socks", "Snug insulated quarter-height wool socks for winter skates and ankle boots.", 17.99, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "quarter", "ribbed", "black", "ski-snow", "thermal", "cushioned", "winter"]),
        ("Blizzard Heavyweight Knee-High", "Extra-tall heavy ribbed wool socks built for winter storm walks.", 25.99, True, STD_SIZES, "products/winter-thermal-tights.jpg",
         ["merino-wool", "knee-high", "ribbed", "earth-tones", "everyday", "thermal", "cushioned", "winter"]),
        ("Cloud Pastel Cashmere Lounge", "Dreamy blush-pastel cashmere socks with gentle non-binding cuff.", 37.99, True, STD_SIZES, "products/winter-cashmere-socks.jpg",
         ["cashmere", "mid-calf", "solid", "pastel", "lounging", "thermal", "seamless-toe", "winter"]),
        ("Freeride Merino Ski Compression", "Anatomical left/right ski socks with graduated warmth and calf support.", 30.99, True, LARGE_SIZES, "products/winter-thermal-tights.jpg",
         ["merino-wool", "over-the-calf", "geometric", "bright-bold", "ski-snow", "compression", "thermal", "winter"]),
        ("Campfire Heavy Ragg Wool Crew", "Classic speckled ragg wool socks crafted for crisp autumn and winter cabins.", 18.99, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "crew", "heathered", "earth-tones", "hiking", "thermal", "transitional"]),
        ("Siberian Thermal Boot Mid-Calf", "Double-cushioned alpaca thermal socks built to conquer freezing commutes.", 26.49, True, LARGE_SIZES, "products/winter-wool-socks.jpg",
         ["alpaca", "mid-calf", "solid", "black", "everyday", "thermal", "cushioned", "winter"]),
        ("Cozy Ribbed Oat Merino Crew", "Chunky oatmeal-ribbed wool socks pairing effortlessly with winter knits.", 20.49, True, ALL_SIZES, "products/winter-cashmere-socks.jpg",
         ["merino-wool", "crew", "ribbed", "white", "lounging", "thermal", "winter"]),
        ("Winter Trail Anti-Blister OTC", "Over-the-calf winter hiking socks combining thermal insulation with arch lock.", 26.99, False, ALL_SIZES, "products/winter-thermal-tights.jpg",
         ["merino-wool", "over-the-calf", "striped", "charcoal", "hiking", "thermal", "anti-blister", "winter"]),
        ("Velvet-Touch Cashmere Ankle", "Plush ankle-length cashmere socks for cozy indoor lounging.", 28.99, True, STD_SIZES, "products/winter-cashmere-socks.jpg",
         ["cashmere", "ankle", "heathered", "pastel", "lounging", "thermal", "winter"]),
        ("Alpine Lodge Geometric Wool", "Striking Nordic geometric merino socks with cushioned footbed.", 22.49, True, ALL_SIZES, "products/winter-wool-socks.jpg",
         ["merino-wool", "crew", "geometric", "navy", "everyday", "thermal", "cushioned", "winter"]),
    ]
    for name, desc, price, in_stock, sizes, img, tags in winter_specs:
        products.append((name, desc, price, in_stock, Category.WINTER, sizes, img, tags))

    # ------------------------------------------------------------------
    # FORMAL (+34 -> 37 total)
    # ------------------------------------------------------------------
    formal_specs = [
        ("Black-Tie Pure Silk Over-the-Calf", "Lustrous silk-blend over-the-calf tuxedo socks that never sag.", 32.99, True, STD_SIZES, "products/formal-dress-socks.jpg",
         ["silk-blend", "over-the-calf", "solid", "black", "black-tie", "seamless-toe", "all-season"]),
        ("Executive Navy Ribbed Dress OTC", "Boardroom-ready over-the-calf ribbed cotton dress socks in classic midnight navy.", 16.99, True, ALL_SIZES, "products/formal-dress-socks.jpg",
         ["cotton", "over-the-calf", "ribbed", "navy", "office", "seamless-toe", "all-season"]),
        ("Mayfair Charcoal Mercerized Crew", "Fine-gauge mercerized cotton crew dress socks with crisp matte sheen.", 14.99, True, ALL_SIZES, "products/formal-dress-socks.jpg",
         ["cotton", "crew", "solid", "charcoal", "office", "breathable", "all-season"]),
        ("Savile Row Pinstripe Mid-Calf", "Tailored navy-and-silver pinstripe socks built for sharp wool suiting.", 16.49, True, STD_SIZES, "products/formal-argyle-socks.jpg",
         ["cotton", "mid-calf", "striped", "navy", "office", "seamless-toe", "all-season"]),
        ("Heritage Burgundy Argyle Dress", "Rich burgundy and charcoal argyle dress socks for refined business-casual flair.", 17.49, True, ALL_SIZES, "products/formal-argyle-socks.jpg",
         ["cotton", "mid-calf", "argyle", "earth-tones", "office", "all-season"]),
        ("Sartorial Merino Fine Dress OTC", "Ultra-thin Italian-spun merino dress socks for temperature-regulated comfort.", 24.99, True, ALL_SIZES, "products/formal-knee-high-socks.jpg",
         ["merino-wool", "over-the-calf", "ribbed", "black", "office", "breathable", "seamless-toe", "transitional"]),
        ("Midnight Polka-Dot Silk Blend", "Subtle micro polka-dot silk-cotton dress socks for weddings and galas.", 22.99, True, STD_SIZES, "products/formal-dress-socks.jpg",
         ["silk-blend", "mid-calf", "polka-dot", "navy", "black-tie", "seamless-toe", "all-season"]),
        ("Bamboo Breathable Executive Crew", "Silky bamboo dress socks that keep feet cool through 12-hour office days.", 15.99, True, ALL_SIZES, "products/formal-dress-socks.jpg",
         ["bamboo", "crew", "solid", "black", "office", "breathable", "all-season"]),
        ("Gala Cashmere-Silk Tuxedo OTC", "Feather-soft cashmere and silk evening socks built for black-tie events.", 38.99, True, STD_SIZES, "products/formal-knee-high-socks.jpg",
         ["cashmere", "over-the-calf", "solid", "black", "black-tie", "thermal", "winter"]),
        ("Geometric Diamond Dress Mid-Calf", "Understated micro-geometric knit socks that elevate navy and grey trousers.", 16.99, True, ALL_SIZES, "products/formal-argyle-socks.jpg",
         ["cotton", "mid-calf", "geometric", "charcoal", "office", "seamless-toe", "all-season"]),
        ("Summer Linen Dress Mid-Calf", "Breathable linen-cotton dress socks tailored for warm-weather linen suits.", 18.49, True, STD_SIZES, "products/formal-argyle-socks.jpg",
         ["linen", "mid-calf", "heathered", "earth-tones", "office", "breathable", "summer"]),
        ("Wall Street Compression Dress OTC", "Discreet light-compression dress socks engineered for all-day standing and travel.", 23.99, True, LARGE_SIZES, "products/formal-knee-high-socks.jpg",
         ["compression-spandex", "over-the-calf", "ribbed", "navy", "office", "compression", "travel", "all-season"]),
        ("Classic Houndstooth Office Crew", "Timeless black-and-white geometric houndstooth socks for crisp dress shoes.", 15.99, True, ALL_SIZES, "products/formal-argyle-socks.jpg",
         ["cotton", "crew", "geometric", "black", "office", "all-season"]),
        ("Espresso Brown Ribbed Dress Crew", "Warm espresso ribbed cotton dress socks crafted to complement cognac oxfords.", 14.49, True, ALL_SIZES, "products/formal-argyle-socks.jpg",
         ["cotton", "crew", "ribbed", "earth-tones", "office", "seamless-toe", "all-season"]),
        ("Royal Navy Argyle Merino Dress", "Refined merino wool argyle dress socks delivering warmth inside dress loafers.", 21.99, True, STD_SIZES, "products/formal-argyle-socks.jpg",
         ["merino-wool", "mid-calf", "argyle", "navy", "office", "thermal", "transitional"]),
        ("Silk-Blend Charcoal Herringbone", "Subtle tonal herringbone dress socks woven from lustrous silk-cotton yarn.", 25.99, True, ALL_SIZES, "products/formal-dress-socks.jpg",
         ["silk-blend", "mid-calf", "geometric", "charcoal", "black-tie", "seamless-toe", "all-season"]),
        ("Vibrant Cobalt Statement Dress", "Bold cobalt-blue mercerized cotton socks for confident sartorial contrast.", 15.49, True, ALL_SIZES, "products/formal-dress-socks.jpg",
         ["cotton", "mid-calf", "solid", "bright-bold", "office", "breathable", "all-season"]),
        ("Micro-Dot Charcoal Bamboo Dress", "Ultra-soft bamboo dress socks dotted with crisp ivory pin-dots.", 16.49, True, ALL_SIZES, "products/formal-dress-socks.jpg",
         ["bamboo", "mid-calf", "polka-dot", "charcoal", "office", "breathable", "all-season"]),
        ("Wedding Ivory Silk Dress Socks", "Elegant ivory silk-blend dress socks tailored for formal ceremonies.", 28.99, True, STD_SIZES, "products/formal-dress-socks.jpg",
         ["silk-blend", "over-the-calf", "solid", "white", "black-tie", "seamless-toe", "all-season"]),
        ("Fine Merino Winter Suit OTC", "Warm yet sleek merino over-the-calf dress socks for cold-weather commutes.", 23.49, True, ALL_SIZES, "products/formal-knee-high-socks.jpg",
         ["merino-wool", "over-the-calf", "solid", "charcoal", "office", "thermal", "winter"]),
        ("Boardroom Pinstripe Charcoal OTC", "Over-the-calf charcoal pinstripe cotton socks with stay-up ribbed cuff.", 17.99, True, LARGE_SIZES, "products/formal-knee-high-socks.jpg",
         ["cotton", "over-the-calf", "striped", "charcoal", "office", "seamless-toe", "all-season"]),
        ("Cashmere Blend Executive Mid-Calf", "Plush cashmere-nylon dress socks built for luxury winter tailoring.", 31.99, True, STD_SIZES, "products/formal-dress-socks.jpg",
         ["cashmere", "mid-calf", "ribbed", "navy", "office", "thermal", "winter"]),
        ("Pastel Lavender Spring Dress Crew", "Soft lavender mercerized cotton socks for daytime weddings and spring suits.", 15.49, True, STD_SIZES, "products/formal-argyle-socks.jpg",
         ["cotton", "crew", "solid", "pastel", "office", "breathable", "transitional"]),
        ("Travel Executive Bamboo OTC", "Odor-resistant bamboo over-the-calf dress socks ideal for business trips.", 18.99, True, ALL_SIZES, "products/formal-knee-high-socks.jpg",
         ["bamboo", "over-the-calf", "solid", "navy", "travel", "office", "breathable", "all-season"]),
        ("Tuxedo Satin-Rib Black Knee-High", "Classic satin-ribbed silk-blend formal socks with hand-linked seamless toe.", 34.49, True, STD_SIZES, "products/formal-knee-high-socks.jpg",
         ["silk-blend", "knee-high", "ribbed", "black", "black-tie", "seamless-toe", "all-season"]),
        ("Modern Colorblock Heel Dress", "Sleek charcoal dress socks accented with a subtle bold-color heel and toe.", 15.99, True, ALL_SIZES, "products/formal-dress-socks.jpg",
         ["cotton", "mid-calf", "colorblock", "bright-bold", "office", "all-season"]),
        ("Autumn Tweed-Tone Argyle OTC", "Over-the-calf heritage argyle socks in warm olive and walnut tones.", 19.49, False, STD_SIZES, "products/formal-argyle-socks.jpg",
         ["merino-wool", "over-the-calf", "argyle", "earth-tones", "office", "transitional"]),
        ("No-Show Dress Loafer Silk Liner", "Invisible silk-cotton loafer liners tailored for sockless formal summer styling.", 14.99, True, STD_SIZES, "products/casual-loafer-socks.jpg",
         ["silk-blend", "no-show", "solid", "black", "office", "breathable", "summer"]),
        ("Fine Striped Multicolor Dress", "Playful narrow-stripe combed cotton socks for creative office wardrobes.", 15.99, True, ALL_SIZES, "products/formal-argyle-socks.jpg",
         ["cotton", "crew", "striped", "multicolor", "office", "all-season"]),
        ("Compression Flight Dress Black", "Graduated compression black dress socks keeping legs energized after flights.", 24.49, True, LARGE_SIZES, "products/formal-knee-high-socks.jpg",
         ["compression-spandex", "over-the-calf", "solid", "black", "travel", "office", "compression", "all-season"]),
        ("Linen-Silk Summer Wedding OTC", "Ultra-cool linen-silk blend dress socks designed for summer outdoor weddings.", 26.99, True, STD_SIZES, "products/formal-dress-socks.jpg",
         ["linen", "over-the-calf", "heathered", "navy", "black-tie", "breathable", "summer"]),
        ("Polka-Dot Crimson Formal Crew", "Crisp navy dress socks punctuated with vibrant polka dots.", 15.49, True, ALL_SIZES, "products/formal-argyle-socks.jpg",
         ["cotton", "crew", "polka-dot", "bright-bold", "office", "seamless-toe", "all-season"]),
        ("Minimalist Slate Merino Crew", "Smooth fine-merino crew dress socks offering all-day cushion without bulk.", 20.99, True, ALL_SIZES, "products/formal-dress-socks.jpg",
         ["merino-wool", "crew", "solid", "charcoal", "office", "arch-support", "all-season"]),
        ("Sartorial Double-Rib Black OTC", "Timeless double-ribbed mercerized cotton over-the-calf formal socks.", 17.49, False, ALL_SIZES, "products/formal-knee-high-socks.jpg",
         ["cotton", "over-the-calf", "ribbed", "black", "black-tie", "seamless-toe", "all-season"]),
    ]
    for name, desc, price, in_stock, sizes, img, tags in formal_specs:
        products.append((name, desc, price, in_stock, Category.FORMAL, sizes, img, tags))

    return products


SEED_PRODUCTS: List[ProductSeed] = _build_extended_catalog()


def wait_for_minio() -> None:
    for _ in range(30):
        try:
            s3_utils.s3_client.list_buckets()
            return
        except Exception:
            time.sleep(2)
    raise RuntimeError("MinIO did not become ready in time.")


def populate() -> None:
    Base.metadata.create_all(bind=engine)
    wait_for_minio()
    s3_utils.ensure_bucket_exists()

    existing_keys = {
        obj["Key"]
        for obj in s3_utils.s3_client.list_objects_v2(Bucket=s3_utils.S3_BUCKET).get("Contents", [])
    }

    for key, source_url in IMAGE_SOURCES.items():
        if key not in existing_keys:
            resp = requests.get(source_url, timeout=20)
            resp.raise_for_status()
            s3_utils.s3_client.put_object(
                Bucket=s3_utils.S3_BUCKET,
                Key=key,
                Body=resp.content,
                ContentType=resp.headers.get("Content-Type", "image/jpeg").split(";")[0],
            )
            logger.info(f"Uploaded '{key}'")

    db = SessionLocal()
    try:
        added = 0
        updated = 0
        for name, desc, price, in_stock, category, sizes, key, tags in SEED_PRODUCTS:
            rows = db.query(Product).filter(Product.name == name).all()
            if not rows:
                db.add(
                    Product(
                        name=name,
                        description=desc,
                        price=price,
                        in_stock=in_stock,
                        category=category,
                        sizes=sizes,
                        image=key,
                        tags=tags,
                    )
                )
                added += 1
            else:
                for row in rows:
                    row.image = key
                    row.tags = tags
                updated += 1

        db.commit()
        logger.info(f"Catalog synced: {added} inserted, {updated} updated (total catalog: {len(SEED_PRODUCTS)} socks).")
    finally:
        db.close()

    if redis_utils.redis_client:
        redis_utils.redis_client.delete("all_products")
    invalidate_recommendation_caches()

    logger.info("Populate complete.")


if __name__ == "__main__":
    populate()
