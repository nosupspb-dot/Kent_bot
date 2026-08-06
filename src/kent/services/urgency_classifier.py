"""Deterministic urgent-safety delay bypass classifier."""


class UrgencyClassifier:
    _phrases = (
        "i want to kill myself",
        "i will kill myself",
        "i am going to hurt myself",
        "someone is attacking",
        "fire in",
        "car crash",
        "can't breathe",
        "cannot breathe",
        "heart attack",
        "je vais me suicider",
        "je veux me tuer",
        "au feu",
        "accident grave",
        "je ne peux pas respirer",
        "crise cardiaque",
        "я хочу покончить с собой",
        "я убью себя",
        "хочу себя убить",
        "пожар",
        "серьёзная авария",
        "серьезная авария",
        "не могу дышать",
        "сердечный приступ",
        "угрожает убить",
        "напал с ножом",
    )

    def is_urgent_safety(self, text: str) -> bool:
        lowered = text.casefold()
        return any(p in lowered for p in self._phrases)
