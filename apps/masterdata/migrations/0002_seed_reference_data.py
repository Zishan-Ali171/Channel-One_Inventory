"""Reference data that is fixed by the requirements (FR-MD-01) or public facts.

Items, people, vendors and opening balances are NOT seeded here: they come
from the store team (import templates, Phase 6).
"""

from django.db import migrations

CATEGORIES = [
    ("A", "ENG Camera", "CAM"),
    ("B", "Camera & Light Battery", "BAT"),
    ("C", "Microphone", "MIC"),
    ("D", "Tripod & Gimbal", "TRP"),
    ("E", "Laptop", "LAP"),
    ("F", "Light", "LGT"),
    ("G", "Memory Card", "MEM"),
    ("H", "Live Unit", "LIV"),
    ("I", "Others Accessories", "ACC"),
]
UOMS = [("PCS", "Pieces"), ("SET", "Set"), ("M", "Metre"), ("KG", "Kilogram"), ("ROLL", "Roll")]
# The 64 districts of Bangladesh: Out Station destinations and correspondent bureaus.
DISTRICTS = [
    "Bagerhat", "Bandarban", "Barguna", "Barishal", "Bhola", "Bogura", "Brahmanbaria", "Chandpur",
    "Chapai Nawabganj", "Chattogram", "Chuadanga", "Cox's Bazar", "Cumilla", "Dhaka", "Dinajpur", "Faridpur",
    "Feni", "Gaibandha", "Gazipur", "Gopalganj", "Habiganj", "Jamalpur", "Jashore", "Jhalokati", "Jhenaidah",
    "Joypurhat", "Khagrachhari", "Khulna", "Kishoreganj", "Kurigram", "Kushtia", "Lakshmipur", "Lalmonirhat",
    "Madaripur", "Magura", "Manikganj", "Meherpur", "Moulvibazar", "Munshiganj", "Mymensingh", "Naogaon",
    "Narail", "Narayanganj", "Narsingdi", "Natore", "Netrokona", "Nilphamari", "Noakhali", "Pabna", "Panchagarh",
    "Patuakhali", "Pirojpur", "Rajbari", "Rajshahi", "Rangamati", "Rangpur", "Satkhira", "Shariatpur", "Sherpur",
    "Sirajganj", "Sunamganj", "Sylhet", "Tangail", "Thakurgaon",
]


def seed(apps, schema_editor):
    Store = apps.get_model("masterdata", "Store")
    Category = apps.get_model("masterdata", "Category")
    UnitOfMeasure = apps.get_model("masterdata", "UnitOfMeasure")
    Location = apps.get_model("masterdata", "Location")
    Store.objects.get_or_create(code="TECH", defaults={"name": "Technical Store"})
    for order, (code, name, prefix) in enumerate(CATEGORIES, start=1):
        Category.objects.get_or_create(code=code, defaults={"name": name, "item_code_prefix": prefix,
                                                            "sort_order": order})
    for code, name in UOMS:
        UnitOfMeasure.objects.get_or_create(code=code, defaults={"name": name})
    for name in DISTRICTS:
        Location.objects.get_or_create(name=name, type="DISTRICT")


class Migration(migrations.Migration):
    dependencies = [("masterdata", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
