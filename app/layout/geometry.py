from dataclasses import dataclass

from app.intake.database import invalid


@dataclass(frozen=True)
class GridRect:
    left: int
    top: int
    right: int
    bottom: int

    def __post_init__(self):
        if any(type(value) is not int for value in self.bounds()):
            raise invalid('rectangle coordinates must be integers')
        if self.left >= self.right or self.top >= self.bottom:
            raise invalid('rectangle dimensions must be positive')

    @classmethod
    def parse(cls, value: object) -> 'GridRect':
        if isinstance(value, list) and len(value) == 4:
            x, y, width, height = value
            if any(type(part) is not int for part in value):
                raise invalid('rectangle coordinates and dimensions must be integers')
            return cls(x, y, x + width, y + height)
        fields = ('left', 'top', 'right', 'bottom')
        if isinstance(value, dict) and value.keys() == set(fields):
            return cls(*(value[field] for field in fields))
        raise invalid('rectangle must be [x, y, width, height] or four named boundaries')

    def bounds(self) -> tuple[int, int, int, int]:
        return self.left, self.top, self.right, self.bottom

    def as_dict(self) -> dict:
        return {
            'left': self.left,
            'top': self.top,
            'right': self.right,
            'bottom': self.bottom,
        }

    def within_page(self, width: int, height: int) -> bool:
        return 0 <= self.left < self.right <= width and 0 <= self.top < self.bottom <= height

    def overlap_area(self, other: 'GridRect') -> int:
        width = min(self.right, other.right) - max(self.left, other.left)
        height = min(self.bottom, other.bottom) - max(self.top, other.top)
        return max(0, width) * max(0, height)
