from string import ascii_uppercase

from apps.core.models import next_value


def next_category_code() -> str | None:
    """First unused letter after the existing ones: J after A–I, then AA, AB… after Z."""
    from .models import Category

    used = {c.upper() for c in Category.objects.values_list("code", flat=True)}
    codes = [*ascii_uppercase, *(a + b for a in ascii_uppercase for b in ascii_uppercase)]
    return next((c for c in codes if c not in used), None)


def generate_item_code(category) -> str:
    """BR-08: PREFIX-NNNN, e.g. CAM-0007. Call inside the saving transaction."""
    from .models import Item

    while True:
        code = f"{category.item_code_prefix}-{next_value(f'ITEM-{category.item_code_prefix}'):04d}"
        if not Item.objects.filter(item_code=code).exists():  # skip codes typed in by hand
            return code
