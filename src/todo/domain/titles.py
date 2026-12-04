from todo.domain.errors import ValidationFailed


def clean_title(raw: str) -> str:
    title = " ".join(raw.split())
    if not title:
        raise ValidationFailed("a title needs at least one visible character")
    return title
