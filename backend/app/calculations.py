"""Calculate with quantities found in cited document passages."""
import operator
import re
from dataclasses import dataclass
from decimal import Decimal, localcontext

from app.multipart_answers import claim_from_passage, extract_part, phrase_pattern
from app.retrieval import search_passages

OPERATIONS = (
    (r"\b(?:sum|total) of (.+?) and (.+)", "+", operator.add),
    (r"\badd (.+?) (?:to|and) (.+)", "+", operator.add),
    (r"\bsubtract (.+?) from (.+)", "-", lambda a, b: b - a),
    (r"\bdifference between (.+?) and (.+)", "-", lambda a, b: abs(a - b)),
    (r"\bmultiply (.+?) by (.+)", "\u00d7", operator.mul),
    (r"^(?:what is|calculate|compute) (.+?) multiplied by (.+)", "\u00d7", operator.mul),
    (r"\bproduct of (.+?) and (.+)", "\u00d7", operator.mul),
    (r"\bdivide (.+?) by (.+)", "\u00f7", operator.truediv),
    (r"^(?:what is|calculate|compute) (.+?) divided by (.+)", "\u00f7", operator.truediv),
    (r"\b(?:quotient of|ratio of) (.+?) (?:by|to|and) (.+)", "\u00f7", operator.truediv),
)
MOTION = re.compile(
    r"^(?:what (?:is|was|would be)|(?:please )?(?:calculate|compute|find|work out|determine|give me))"
    r"\s+(?:the\s+)?(?:average\s+)?(velocity|speed)\b(?:\s+(?:of|for)\s+([^?.]+))?[?.\s]*$",
    re.I,
)
MOTION_OPERAND = re.compile(
    r"^(?:please )?(?:calculate|compute|find|work out|determine)\s+(?:the\s+)?"
    r"(?:(elapsed time|travel time|duration|distance(?: traveled)?)\b)(?:\s+(?:of|for)\s+([^?.]+))?$",
    re.I,
)
DIRECTION = re.compile(
    r"\b(north(?:east|west)?|south(?:east|west)?|east|west)(?:ward(?:s)?|bound)?\b", re.I
)
UNIT_GROUPS = (
    ("m", "distance", "1", r"m|met(?:er|re)s?"),
    ("km", "distance", "1000", r"km|kilomet(?:er|re)s?"),
    ("cm", "distance", ".01", r"cm|centimet(?:er|re)s?"),
    ("mi", "distance", "1609.344", r"mi|miles?"),
    ("s", "time", "1", r"s|secs?|seconds?"),
    ("min", "time", "60", r"mins?|minutes?"),
    ("h", "time", "3600", r"h|hrs?|hours?"),
    ("kg", "mass", "1", r"kg|kilograms?"),
    ("g", "mass", ".001", r"g|grams?"),
    ("bytes", "size", "1", r"bytes?"),
    ("kB", "size", "1000", r"kb|kilobytes?"),
    ("MB", "size", "1000000", r"mb|megabytes?"),
    ("m/s", "speed", "1", r"m\s*/\s*(?:secs?|s)|(?:m|met(?:er|re)s?)\s+per\s+second"),
    ("km/h", "speed", "0.2777777777777777777777777778", r"km\s*/\s*(?:hrs?|h)|kph|(?:km|kilomet(?:er|re)s?)\s+per\s+hour"),
    ("mph", "speed", "0.44704", r"mph|miles?\s+per\s+hour"),
    ("USD", "USD", "1", r"usd|dollars?"),
    ("EUR", "EUR", "1", r"eur|euros?"),
    ("GBP", "GBP", "1", r"gbp|pounds sterling"),
    ("INR", "INR", "1", r"inr|rupees?"),
)
CURRENCIES = {"$": "USD", "\u20ac": "EUR", "\u00a3": "GBP", "\u20b9": "INR"}
NUMBER = r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3}){1,5}|[0-9]{1,18})(?:\.[0-9]{1,12})?"
QUANTITY = re.compile(
    "(?<![\\w.,])(?P<currency>[$\u20ac\u00a3\u20b9])?[ \t]*(?P<number>" + NUMBER + r")"
    r"(?:\s*(?P<unit>" + "|".join(group[3] for group in reversed(UNIT_GROUPS)) + r")(?![\w/]))?"
    "(?![\\w/.,][0-9]|\\w|[/\u00b0%])", re.I,
)


@dataclass(frozen=True)
class Quantity:
    value: Decimal
    unit: str = ""
    dimension: str = ""
    factor: Decimal = Decimal(1)

    def show(self):
        return display(self.value, self.unit)


def display(value, unit=""):
    # Keep enough significant digits to show non-integer results without long recurring decimals.
    number = format(Decimal(f"{value:.10g}"), "f")
    if "." in number and unit not in {"USD", "EUR", "GBP", "INR"}:
        number = number.rstrip("0").rstrip(".")
    return number + (f" {unit}" if unit else "")


def parse_quantity(match):
    value = Decimal(match["number"].replace(",", ""))
    symbol, suffix = match["currency"], match["unit"]
    if suffix:
        name, dimension, factor, _ = next(
            group for group in UNIT_GROUPS if re.fullmatch(group[3], suffix, re.I)
        )
        if symbol and CURRENCIES[symbol] != dimension:
            return None
        return Quantity(value, name, dimension, Decimal(factor))
    if symbol:
        currency = CURRENCIES[symbol]
        return Quantity(value, currency, currency)
    return Quantity(value)


def measurement(document_id, label, context, generate, dimension=""):
    name = re.sub(r"^(?:the|a|an)\s+", "", label, flags=re.I)
    action = re.fullmatch(r"(.+) \((grow|earn|spend|produce|weigh|travel|increase|decrease)\)", name, re.I)
    if action:
        subject, verb = action.groups()
        past = {"grow": "grew", "spend": "spent", "travel": "travell?ed"}.get(
            verb.lower(), verb.rstrip("e") + "ed")
        pattern = re.compile(r"\b" + phrase_pattern(subject) + r"\b(?:(?!\b(?:while|whereas|but|and the)\b)[^.!?\n]){0,100}?\b(?:"
                             + verb + r"s?|" + past + r")\s+(?:by\s+)?", re.I)
        values = {}
        for passage in search_passages(document_id, name):
            for occurrence in pattern.finditer(passage["text"]):
                match = QUANTITY.match(passage["text"], occurrence.end())
                if not match:
                    continue
                value = parse_quantity(match)
                if not value or not value.unit:
                    continue
                quote = passage["text"][occurrence.start():match.end()]
                values[value.dimension, value.value * value.factor] = (
                    value, claim_from_passage(passage, label, quote))
        return next(iter(values.values())) if len(values) == 1 else None
    label_pattern = phrase_pattern(name)
    if dimension == "time" and name.casefold() == "time":
        label_pattern = r"(?:elapsed[ \t]+|travel[ \t]+)?time"
    anchored = re.compile(
        r"(?:^|(?<=[.!?])[ \t]+)[ \t]*(?:the[ \t]+)?(?P<label>" + label_pattern
        + r")(?:[ \t]+(?:is|was|of|equals?|took))?[ \t]*[:=]?[ \t]*",
        re.I | re.M,
    )
    candidates = {}
    for passage in search_passages(document_id, f"{name} {context}"):
        text = passage["text"]
        for occurrence in anchored.finditer(text):
            match = QUANTITY.match(text, occurrence.end())
            if not match:
                continue
            value = parse_quantity(match)
            if value and not value.unit and re.match(r"[ \t]+[A-Za-z]", text[match.end():]):
                continue
            if value is None or (dimension and value.dimension != dimension):
                continue
            # Include the direction only when it directly follows the cited measurement.
            direction = re.match(r"\s+" + DIRECTION.pattern, text[match.end():], re.I)
            end = match.end() + (direction.end() if direction else 0)
            quote = text[occurrence.start("label"):end]
            key = (value.dimension, value.value * value.factor, direction[1].casefold() if direction else None)
            candidates.setdefault(key, (value, claim_from_passage(passage, label, quote)))
    if len(candidates) > 1:
        return None
    if candidates:
        return next(iter(candidates.values()))

    claim = extract_part(
        document_id, f"What is the exact numeric value and unit for {label}", context, None, generate,
    )
    if not claim:
        return None
    match = QUANTITY.fullmatch(claim["sentence"].strip())
    if not match:
        return None
    value = parse_quantity(match)
    if value is None or (dimension and value.dimension != dimension):
        return None
    tail = claim["quote"].split(claim["sentence"], 1)
    # An unrecognized unit must not turn a quoted measurement into a unitless number.
    if not value.unit and len(tail) > 1 and re.match(r"\s*[/°%]|\s+[A-Za-z]", tail[1]):
        return None
    return value, claim


def displacement_direction(document_id, context):
    pattern = re.compile(
        r"(?:^|\n)[ \t]*(?:displacement direction|direction of displacement)\s*[:=]\s*"
        + DIRECTION.pattern, re.I
    )
    candidates = {}
    for passage in search_passages(document_id, f"displacement direction {context}"):
        for match in pattern.finditer(passage["text"]):
            direction = match[1].casefold()
            candidates.setdefault(direction, claim_from_passage(passage, direction, match.group().strip()))
    return next(iter(candidates.items())) if len(candidates) == 1 else None


def result(message, measurements, status="calculated"):
    claims = []
    for label, (value, claim) in measurements.items():
        shown = value.show() if isinstance(value, Quantity) else value
        claims.append({**claim, "sentence": f"{label[0].upper() + label[1:]} = {shown}."})
    return {"claims": claims, "status": status, "message": message}


def explicit_arithmetic(document_id, question, generate):
    comparison = re.fullmatch(
        r"how much (more|less) did (.+?) (grow|earn|spend|produce|weigh|travel|increase|decrease) than (.+)",
        question, re.I,
    )
    if comparison:
        direction, first, action, second = comparison.groups()
        if direction.lower() == "less":
            first, second = second, first
        # Use the existing unit checks, cited operands and signed subtraction.
        question = f"subtract {second} ({action}) from {first} ({action})"
    for pattern, symbol, calculate in OPERATIONS:
        match = re.search(pattern + r"$", question, re.I)
        if match:
            break
    else:
        return None
    labels = [part.strip() for part in match.groups()]
    if not all(labels) or len(set(label.casefold() for label in labels)) < 2:
        return None
    readings = [measurement(document_id, label, "", generate) for label in labels]
    verified = {label: reading for label, reading in zip(labels, readings) if reading}
    missing = [label for label, reading in zip(labels, readings) if not reading]
    if missing:
        return result("I couldn't verify a unique quantity for " + " and ".join(missing) + ".", verified, "partial")

    (left, _), (right, _) = readings
    same_dimension = left.dimension == right.dimension
    if symbol in {"+", "-"} and not same_dimension:
        return result("I need compatible units to add or subtract these quantities.", verified, "partial")
    if symbol == "\u00f7" and right.value == 0:
        return result("Division by zero is undefined.", verified, "partial")

    if symbol in {"+", "-"} or (symbol == "\u00f7" and same_dimension):
        second = right.value * right.factor / left.factor
        unit = "" if symbol == "\u00f7" else left.unit
    else:
        second = right.value
        unit = " ".join(filter(None, (left.unit, "\u00d7 " + right.unit if left.unit and right.unit else right.unit)))
        if symbol == "\u00f7" and right.unit:
            unit = f"{left.unit or '1'}/{right.unit}"
    if pattern.startswith(r"\bsubtract"):
        equation = f"{display(second, left.unit)} - {left.show()}"
    elif pattern.startswith(r"\bdifference"):
        equation = f"|{left.show()} - {display(second, left.unit)}|"
    else:
        second_unit = left.unit if same_dimension and symbol != "\u00d7" else right.unit
        equation = f"{left.show()} {symbol} {display(second, second_unit)}"
    return result(f"{equation} = {display(calculate(left.value, second), unit)}.", verified)


def average_motion(document_id, match, generate):
    target, context = match[1].casefold(), match[2] or ""
    displacement = measurement(document_id, "displacement", context, generate, "distance") if target == "velocity" else None
    distance_label = "displacement" if displacement else "distance"
    distance = displacement or measurement(document_id, "distance", context, generate, "distance")
    duration = measurement(document_id, "time", context, generate, "time")
    readings = {label: reading for label, reading in ((distance_label, distance), ("time", duration)) if reading}
    direction = None
    if displacement:
        value, claim = displacement
        quoted = claim["quote"]
        for candidate in QUANTITY.finditer(quoted):
            if parse_quantity(candidate) == value:
                found = re.match(r"[ \t]+" + DIRECTION.pattern + r"(?=[,.;!?\n]|$)", quoted[candidate.end():])
                if found:
                    direction = found[1].casefold()
                    break
        if not direction:
            found = displacement_direction(document_id, context)
            if found:
                direction, claim = found
                readings["direction"] = direction, claim
    if not distance or not duration:
        speed = measurement(document_id, "speed", context, generate, "speed")
        if speed:
            readings["speed"] = speed
            message = f"The document gives a speed of {speed[0].show()}."
            if target == "velocity":
                message += " Velocity also needs a direction. I couldn't verify it from the displacement."
            return result(message, readings, "partial" if target == "velocity" else "calculated")
        return result("I need a verified distance or displacement and elapsed time to calculate the rate.", readings, "partial")
    if duration[0].value <= 0:
        return result("Elapsed time must be greater than zero.", readings, "partial")
    if distance[0].value < 0 and not displacement:
        return result("Distance traveled cannot be negative.", readings, "partial")
    unit = f"{distance[0].unit}/{duration[0].unit}"
    # These units retain the source scale, for example km and h produce km/h.
    rate = distance[0].value / duration[0].value
    expression = f"{distance[0].show()} \u00f7 {duration[0].show()} = {display(rate, unit)}"
    if direction and rate < 0:
        return result("The cited displacement has both a negative sign and a direction. I need a clear sign convention.",
                      readings, "partial")
    if target == "velocity" and not direction and not (displacement and rate == 0):
        description = "Velocity magnitude" if displacement else "Average speed"
        return result(f"{description}: {expression}. I couldn't verify a direction for the displacement.",
                      readings, "partial")
    direction_text = f" {direction}" if direction and rate else ""
    return result(f"Average {target}: {expression}{direction_text}.", readings)


def travel_quantity(document_id, match, generate):
    distance_requested = match[1].casefold().startswith("distance")
    target = "distance" if distance_requested else "time"
    context = match[2] or ""
    second_label = "time" if distance_requested else "distance"
    speed = measurement(document_id, "speed", context, generate, "speed")
    second = measurement(document_id, second_label, context, generate, second_label)
    readings = {label: reading for label, reading in (("speed", speed), (second_label, second)) if reading}
    if not speed or not second:
        return result(f"I need a verified speed and {second_label} to calculate the {target}.",
                      readings, "partial")
    rate, other = speed[0], second[0]
    if rate.value < 0 or other.value < 0:
        return result("Speed, time and travel distance cannot be negative.", readings, "partial")
    if not distance_requested and rate.value == 0:
        return result("Travel time cannot be determined by dividing by zero speed.", readings, "partial")
    # Convert to the speed's conventional distance and time units before applying the formula.
    rate_units = {"m/s": ("m", "s", 1, 1), "km/h": ("km", "h", 1000, 3600),
                  "mph": ("mi", "h", Decimal("1609.344"), 3600)}
    distance_unit, time_unit, distance_factor, time_factor = rate_units[rate.unit]
    if distance_requested:
        time = other.value * other.factor / time_factor
        expression = f"{rate.show()} \u00d7 {display(time, time_unit)} = {display(rate.value * time, distance_unit)}"
    else:
        distance = other.value * other.factor / distance_factor
        expression = f"{display(distance, distance_unit)} \u00f7 {rate.show()} = {display(distance / rate.value, time_unit)}"
    return result(f"Calculated {target}: {expression}.", readings)


def calculation_answer(document_id, question, generate):
    question = question.strip().rstrip("?.! ")
    motion = MOTION.fullmatch(question)
    with localcontext() as context:
        context.prec = 40
        if motion:
            return average_motion(document_id, motion, generate)
        operand = MOTION_OPERAND.fullmatch(question)
        if operand:
            return travel_quantity(document_id, operand, generate)
        return explicit_arithmetic(document_id, question, generate)
