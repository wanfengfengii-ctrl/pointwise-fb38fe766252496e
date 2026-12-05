from app.layout.placements import DraftPage


def build_preview(pages: tuple[DraftPage, ...]) -> list[dict]:
    return [
        {
            'page_key': page.page_key,
            'width': page.width,
            'height': page.height,
            'page_order': page_order,
            'cards': [placement.as_dict() for placement in page.cards],
        }
        for page_order, page in enumerate(pages, 1)
    ]
