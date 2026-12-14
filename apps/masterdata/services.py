from apps.core.models import next_value


def generate_item_code(category) -> str:
    """BR-08: PREFIX-NNNN, e.g. CAM-0007. Call inside the saving transaction."""
    from .models import Item

    while True:
        code = f"{category.item_code_prefix}-{next_value(f'ITEM-{category.item_code_prefix}'):04d}"
        if not Item.objects.filter(item_code=code).exists():  # skip codes typed in by hand
            return code
