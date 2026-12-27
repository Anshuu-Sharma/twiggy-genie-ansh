"""Extract checkable meal restrictions before the agent chooses any tool."""

import re
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

SMALL = dict(
    zip(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
        range(20),
    )
)
SMALL.update(
    dict(
        zip(
            "twenty thirty forty fifty sixty seventy eighty ninety".split(),
            range(20, 100, 10),
        )
    )
)
SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100000}
NUM_WORD = "(?:" + "|".join((*SMALL, *SCALES)) + ")"
NUM_PHRASE = re.compile(rf"\b{NUM_WORD}(?:[\s-]+(?:and\s+)?{NUM_WORD})*\b")


def normalize_numbers(text):
    text = re.sub(
        r"(?<=\d),(?=\d)", "", text.casefold().replace("’", "'").replace("‘", "'")
    )
    text = re.sub(r"\b(?:an?|one)\s+(hundred|thousand|lakh)\b", r"one \1", text)

    def convert(match):
        if match[0] == "one":
            numeric = re.search(
                rf"(?:{CURRENCY}|{LIMIT})\s*$", text[: match.start()]
            ) or re.match(rf"\s*(?:{CURRENCY}|{TIME_UNIT})\b", text[match.end() :])
            return "1" if numeric else "one"
        total = part = 0
        for word in re.findall(r"[a-z]+", match[0]):
            if word in SMALL:
                part += SMALL[word]
            elif word == "hundred":
                part = max(part, 1) * 100
            elif word in SCALES:
                total += max(part, 1) * SCALES[word]
                part = 0
        return str(total + part)

    return NUM_PHRASE.sub(convert, text)


CURRENCY = r"(?:₹|rs\.?|inr|rupees?|rupaye|bucks)"
LIMIT = r"(?:no more than|not more than|at most|up to|upto|within|(?:budget|spending limit|price limit|limit)(?:\s+(?:is|of|at))?|maximum(?: of)?|max|less than|below|under|cheaper than|<=|<)"
AMOUNT = r"\d+(?:\.\d+)?"
TIME_UNIT = (
    r"(?:minutes?|mins?|hours?|hrs?|seconds?|people|portions?|servings?|plates?)"
)
PRICE = re.compile(
    rf"(?<!\w)(?:(?P<limit>{LIMIT})\s*(?:{CURRENCY}\s*)?|(?P<currency>{CURRENCY})\s*)(?P<value>{AMOUNT})(?!\d|\.\d)(?!\s*{TIME_UNIT}\b)"
)
SUFFIX_PRICE = re.compile(
    rf"\b(?P<value>{AMOUNT})\s*(?:{CURRENCY}\b(?:\s+(?:or less|max|maximum))?|(?:to spend|or less|max(?:imum)?|budget)\b)"
)
ETA = re.compile(
    rf"(?P<limit>{LIMIT})?\s*(?P<value>{AMOUNT})\s*(?P<unit>minutes?|mins?|hours?|hrs?)\b"
)


def ceiling(value, qualifier):
    strict = qualifier in {"under", "below", "less than", "cheaper than", "<"}
    rounded = value.to_integral_value(rounding=ROUND_CEILING if strict else ROUND_FLOOR)
    return max(0, int(rounded) - int(strict))


def money_and_time(text):
    prices = [ceiling(Decimal(m["value"]), m["limit"]) for m in PRICE.finditer(text)]
    prices.extend(
        ceiling(Decimal(m["value"]), None) for m in SUFFIX_PRICE.finditer(text)
    )
    times = [
        ceiling(
            Decimal(m["value"]) * (60 if m["unit"].startswith("h") else 1), m["limit"]
        )
        for m in ETA.finditer(text)
    ]
    result = {}
    if prices:
        result["max_price"] = min(prices)
    if times:
        result["max_eta"] = min(times)
    return result


def portion_count(text, dish_words=()):
    # Remove monetary and time expressions before interpreting a serving count.
    rest = SUFFIX_PRICE.sub(" ", PRICE.sub(" ", ETA.sub(" ", text)))
    if re.search(r"\b(?:one|\d+)\s*(?:or|to|[-–])\s*(?:one|\d+)\b", rest):
        return None
    groups = {"pair": 2, "couple": 2, "dozen": 12}
    atom = re.compile(
        r"\b(?P<count>\d+|one|another|an?)\b(?:\s+(?P<unit>pairs?|couples?|dozens?)\b)?"
    )

    def value(match):
        count = match["count"]
        unit = (match["unit"] or "").rstrip("s")
        return (int(count) if count.isdigit() else 1) * groups.get(unit, 1)

    # Bind each quantity to its food or portion modifiers, stopping at the
    # next clause. This keeps party sizes and recipient counts out of the sum.
    modifiers = {
        "of",
        "more",
        "extra",
        "additional",
        "plate",
        "portion",
        "serving",
        "piece",
    }

    def food_phrase(start, end):
        words = rest[start:end].strip().split()
        return all(
            w in dish_words or w.rstrip("s") in dish_words or w.rstrip("s") in modifiers
            for w in words
        )

    atoms = list(atom.finditer(rest))

    def preceding(position):
        return next(
            (
                m
                for m in reversed(atoms)
                if m.end() <= position and food_phrase(m.end(), position)
            ),
            None,
        )

    recipient = r"(?:(?:my|our|your|the) )?[a-z]+"
    allocations = []
    for target in re.finditer(rf"\bfor {recipient}\b", rest):
        count = preceding(target.start())
        if count:
            allocations.append(count)

    party = re.search(
        r"\b(\d+) (?:of us|people|persons|guests|diners|friends|colleagues)\b", rest
    )
    # A split party needs both subgroup sizes and both serving counts.
    remainder = re.search(
        r"\b(?:the rest|the others|the remainder|everyone else|the other half)\b", rest
    )
    if remainder:
        if not party:
            return None
        group_size = int(party[1])
        left = rest[party.end() : remainder.start()]
        subgroup = re.search(
            r"\b(half|one third|a third|one quarter|a quarter|one|\d+)(?: of (?:them|us))? (?:want|wants|need|needs|will have|would like) ",
            left,
        )
        if not subgroup:
            return None
        denominator = {
            "half": 2,
            "one third": 3,
            "a third": 3,
            "one quarter": 4,
            "a quarter": 4,
        }.get(subgroup[1])
        if denominator and group_size % denominator:
            return None
        size = (
            group_size // denominator
            if denominator
            else (1 if subgroup[1] == "one" else int(subgroup[1]))
        )
        first = atom.match(left, subgroup.end())
        other = re.match(
            r"\s+(?:want|wants|need|needs|will have|would like) ",
            rest[remainder.end() :],
        )
        second = atom.match(rest, remainder.end() + other.end()) if other else None
        if remainder[0] == "the other half" and size * 2 != group_size:
            return None
        if not first or not second or not 0 < size < group_size:
            return None
        return size * value(first) + (group_size - size) * value(second)

    distributions = list(re.finditer(r"\b(?:each|apiece|per person)\b", rest))
    if len(distributions) > 1:
        # Evaluate explicitly separated allocations with their own headcounts.
        # A missing headcount in any clause leaves the whole order ambiguous.
        clauses = re.split(r"\s+(?:and|plus)\s+|,\s*", rest)
        if len(clauses) != len(distributions) or any(
            not re.search(r"\b(?:each|apiece|per person)\b", clause)
            for clause in clauses
        ):
            return None
        totals = [portion_count(clause, dish_words) for clause in clauses]
        return None if None in totals else sum(totals)
    if distributions:
        each = distributions[0]
        count = preceding(each.start())
        if count is None:
            return None
        fixed = sum(value(m) for m in allocations if m.start() != count.start())
        companion = re.search(
            r"\b(my|our|\d+) [a-z]+ (is|are) (?:joining|accompanying) me\b", rest
        )
        if companion and (companion[1].isdigit() or companion[2] == "is"):
            size = int(companion[1]) if companion[1].isdigit() else 1
            return fixed + (1 + size) * value(count)
        member = r"(?:(?:my|our|your|the) )?(?:(?:\d+|one|both) )?[a-z]+"
        people = re.search(
            rf"\bfor ({member}(?:,\s*{member})*(?:,? and {member})+)\b", rest
        )
        if people:
            sizes = []
            for person in re.split(r",\s*(?:and )?| and ", people[1]):
                number = re.search(r"\b(\d+)\b", person)
                if "both" in person.split():
                    sizes.append(2)
                    continue
                if not number and re.match(r"(?:my|our|your|the) .+s$", person):
                    return None
                sizes.append(int(number[1]) if number else 1)
            return fixed + sum(sizes) * value(count)
        if party:
            return fixed + int(party[1]) * value(count)
        return None

    if allocations:
        return sum(value(m) for m in allocations)
    for count in atoms:
        if count["unit"]:
            return value(count)
    for count, word in re.findall(r"\b(\d+|one)\s+([a-z]+)\b", rest):
        if word in dish_words or word.removesuffix("s") in dish_words:
            return int(count) if count.isdigit() else 1
    n = r"(?P<n>\d+|one|do|teen)"
    for pattern in (
        rf"\b{n}\s+(?:plates?|servings?|portions?|people|persons?|guests?)\b",
        rf"\b(?:order|add|get(?: me)?|for|make it|quantity(?: of)?|mujhe)\s+{n}\b",
        rf"^{n}\s+(?!stars?\b)\w+",
    ):
        match = re.search(pattern, rest.strip())
        if match:
            word = match["n"]
            return int(word) if word.isdigit() else {"one": 1, "do": 2, "teen": 3}[word]
    return 2 if re.fullmatch("do kar|double it", rest.strip()) else 1


# Aliases refer to the seven declarations present in the official catalog.
ALLERGEN_WORDS = {
    "tree_nut": r"tree[ _-]?nuts?|cashews?|almonds?|walnuts?|pistachios?|hazelnuts?|pecans?|badam|kaju",
    "peanut": r"peanuts?|groundnuts?|moongfali|mungfali",
    "dairy": r"dairy|milk(?: products?)?|lactose",
    "egg": r"eggs?|anda",
    "gluten": r"gluten|wheat",
    "soy": r"soy(?:a)?(?:beans?)?",
    "shellfish": r"shellfish|prawns?|shrimps?|crabs?|lobsters?",
    "nuts": r"nuts?",
}
INGREDIENT = re.compile(
    r"\b(?:"
    + "|".join(f"(?P<{name}>{words})" for name, words in ALLERGEN_WORDS.items())
    + r")\b"
)
PREFIX = re.compile(
    r"\b(?:can(?:not| not|'t) (?:eat|have|tolerate|consume)|(?:don't|do not|never) (?:eat|consume)|(?:sensitive|intolerant|allergic|anaphylactic|react(?:s|ed)?(?: badly| severely| strongly)?|(?:have|has) (?:a |an )?(?:bad |severe |allergic )?reaction) to|my allerg(?:ens?|ies|y) (?:are|is)|allerg(?:y|ies) to|free (?:of|from)|must avoid|cut out|keep away from|stay clear of|stay away from|steer clear of|leave out|omit|(?:doesn't|does not|shouldn't|should not|must not) (?:contain|include|have)|avoid(?:ing)?|exclud(?:e|ing)|without|bina|no(?!\s+(?:more than|later than)))\b\s*|\b(?:allergens?|allerg(?:y|ies))\s*:\s*",
    re.I,
)
END = re.compile(
    r"[.;!?]|\b(?:so|but|under|below|within|because|budget|please|today|tonight|this time|for this meal|less than|that arrives|(?:and\s+)?(?:i(?:'m)?|order|find|show|suggest|give|get|add|deliver|make|looking)\b|in (?:my|the|this|any) (?:food|meal|dish|order)|for (?:me|my|lunch|dinner|breakfast))\b"
)
# Scope reactions to the ingredient clause, and keep unknown triggers unverified.
REACTION = (
    r"(?:make|cause)s? (?:my|our|his|her|their) (?:throat|tongue|lips?|face|airway) (?:to )?(?:close|swell|tighten)(?: up)?"
    r"|(?:give|cause|trigger|induce)s?(?: me| us)? (?:an? )?"
    r"(?:hives|rash(?:es)?|swelling|anaphylaxis|allergic reactions?|breathing problems)"
    r"|(?:is|are) (?:very |extremely )?(?:dangerous|unsafe|life[- ]threatening|deadly|harmful)"
    r"(?: for (?:me|us))?"
)
SUFFIX = re.compile(
    r"\b([\w-]+(?:[ -]nuts?)?)\s*[- ](?:free|allerg(?:y|ies)|intoleran(?:t|ce)|sensitivity|nahi"
    r"|(?:makes?|gets?) (?:me|us) (?:sick|ill)|(?:doesn't|does not|don't|do not) agree with (?:me|us)|(?:is|are) (?:out of the question|a trigger for (?:me|us))|(?:is|are) (?:forbidden|off[- ]limits|a no[- ]go)|"
    + REACTION
    + r")\b"
)
UNSPECIFIED = re.compile(
    r"\b(?:have|has|severe|food|my|an?)\s+(?:food\s+)?allerg(?:y|ies)\b"
)


# Catch reactions whether the food appears before or after the symptom.
# Never infer a specific ingredient from the current cart or dining history.
SYMPTOM = re.compile(
    r"\b(?:itch(?:y|ing|es)?|hives|rash(?:es)?|anaphylaxis|anaphylactic|allergic reaction|"
    r"(?:difficulty|trouble|problems?) breathing|(?:can't|cannot) breathe|"
    r"(?:throat|tongue|lips?|face|airway) (?:to )?(?:clos\w+|swell\w*|tighten\w*)|"
    r"swelling|wheezing)\b"
)


# A hazard declaration still needs to block checkout when the grammar of
# the sentence cannot be mapped to a conventional "avoid X" request.
HAZARD = re.compile(
    r"\b(?:allerg(?:ic|y|ies)|intoleran(?:t|ce)|anaphyla\w*|cross[- ]contact|"
    r"cross[- ]contamin\w*|life[- ]threatening|hospitali[sz]\w*|"
    r"(?:can't|cannot|mustn't|must not) (?:risk|touch|be exposed to|be near)|"
    r"(?:bad|serious|severe|dangerous|adverse) reaction|"
    r"(?:is|are) (?:a )?(?:medical risk|unsafe|dangerous|deadly|forbidden)|"
    r"(?:strictly |absolutely )?(?:off[- ]limits|no[- ]go))\b"
)


# Independent second pass for separated verb/object constructions and
# restrictions where the ingredient is introduced before the prohibition.
EXCLUDE_OBJECT = re.compile(
    r"\b(?:leave|keep|take|cut|filter|strip|pick)\s+(?P<object>[\w ,\-]{1,90}?)\s+"
    r"(?:out|off|away)(?:\s+(?:of|from)\s+(?:(?:my|our|the|this|any) )?(?:meal|dish|food|order|plate|bag|cart))?\b"
)
PROHIBITION = re.compile(
    r"\b(?:cannot|can't|mustn't|must not|never|no trace(?:s)?|exclude|forbidden|"
    r"skip|avoid|keep away|stay away|leave out|do not (?:put|use|include|add)|"
    r"don't (?:put|use|include|add)|shouldn't (?:have|contain)|isn't allowed|aren't allowed)\b"
)


def exclusions(text):
    """Return recognized exclusions, unverified terms, and the remaining dish request."""
    avoid = set()
    unknown = set()
    spans = []

    def record(term):
        for match in INGREDIENT.finditer(term):
            if match.lastgroup == "nuts":
                avoid.update(("peanut", "tree_nut"))
            else:
                avoid.add(match.lastgroup)
        residual = INGREDIENT.sub(" ", term)
        residual = re.sub(
            r"\b(?:and|or|aur|ya|any|all|also|even|at|of|with|anything|containing|traces?|products?|strictly|whatsoever|either|the|a|an)\b",
            " ",
            residual,
        )
        other = " ".join(re.findall(r"[\w]+", residual))
        if other:
            unknown.add(other[:60])
        elif not INGREDIENT.search(term):
            unknown.add("unspecified ingredient")

    prefixes = list(PREFIX.finditer(text))
    for index, m in enumerate(prefixes):
        boundary = END.search(text, m.end())
        end = boundary.start() if boundary else len(text)
        if index + 1 < len(prefixes):
            end = min(end, prefixes[index + 1].start())
        clause = text[m.end() : end].strip(" ,")
        if m[0].strip() == "no" and re.match(
            r"(?:thanks|thank you|need|problem|changes)\b", clause
        ):
            continue
        record(clause)
        spans.append((m.start(), end))
    for m in SUFFIX.finditer(text):
        if any(a < m.end() and m.start() < b for a, b in spans):
            continue
        start = m.start()
        while True:
            preceding = re.search(
                r"([\w-]+(?:[ -]nuts?)?)(,\s*(?:and\s+|or\s+)?|\s+(?:and|or)\s+)$",
                text[:start],
            )
            if not preceding:
                break
            if not INGREDIENT.fullmatch(preceding[1]) and not re.search(
                r"\b(?:and|or)\b", preceding[2]
            ):
                break
            start = preceding.start()
        term = text[start : m.end(1)]
        if term in {"food", "severe", "an", "my", "any", "have"} and "allerg" in m[0]:
            unknown.add("unspecified ingredient")
        else:
            record(term)
        spans.append((start, m.end()))
    for clause in re.finditer(r"[^.;!?]+", text):
        covered = any(clause.start() <= a < clause.end() for a, b in spans)
        if not SYMPTOM.search(clause[0]) and (covered or not HAZARD.search(clause[0])):
            continue
        triggers = list(INGREDIENT.finditer(clause[0]))
        for trigger in triggers:
            record(trigger[0])
        if not triggers and not covered:
            unknown.add("unspecified ingredient")
        spans.append(clause.span())
    for m in EXCLUDE_OBJECT.finditer(text):
        # "Take two off" changes a count; it is not an ingredient rule.
        if re.fullmatch(
            r"(?:one|\d+)(?: (?:portions?|plates?|servings?))?", m["object"]
        ):
            continue
        record(m["object"])
        spans.append(m.span())
    for clause in re.finditer(r"[^.;!?]+", text):
        if not PROHIBITION.search(clause[0]):
            continue
        candidates = list(INGREDIENT.finditer(clause[0]))
        if candidates and not any(
            INGREDIENT.search(text[a:b])
            for a, b in spans
            if clause.start() <= a < clause.end()
        ):
            for ingredient in candidates:
                record(ingredient[0])
                spans.append(
                    (
                        clause.start() + ingredient.start(),
                        clause.start() + ingredient.end(),
                    )
                )
            if len(candidates) == 1:
                unknown.difference_update({"it", "that", "this", "them"})
    if not spans and UNSPECIFIED.search(text):
        unknown.add("unspecified ingredient")
    clean = list(text)
    for start, end in spans:
        clean[start:end] = " " * (end - start)
    return sorted(avoid), sorted(unknown), "".join(clean)


PERSONAL_PREFIX = re.compile(
    r"\b(?:i (?:can(?:not| not|'t) (?:have|eat|consume|tolerate)|(?:am )?(?:allergic|intolerant|sensitive) to)|i'm (?:allergic|intolerant|sensitive) to|my allerg(?:ens?|ies|y) (?:are|is))\s+"
)


def personal_allergens(text):
    """Save explicit first-person restrictions to the signed-in profile."""
    labels = set()
    if re.search(r"\b(?:today|tonight|this time|for this meal)\b", text):
        return []
    for m in PERSONAL_PREFIX.finditer(text):
        end = END.search(text, m.end())
        clause = text[m.end() : end.start() if end else len(text)]
        labels.update(exclusions("avoid " + clause)[0])
    for match in re.finditer(
        r"\bi have (?:an? )?([\w ,\-]+?)\s+(?:allergy|allergies|intolerance)\b", text
    ):
        labels.update(exclusions("avoid " + match[1])[0])
    return sorted(labels)


# Resolve sensory preferences before parsing "no X" as a missing ingredient.
MILD = re.compile(
    r"\b(?:(?:i\s+)?(?:do not|don't|dont)\s+want\s+(?:anything\s+|any\s+)?(?:spicy|hot and spicy)"
    r"|(?:nothing|not|no|non)[ -]+(?:too )?spicy|low spice|mirch[i]? nahi(?: chahiye)?|kam teekha)\b(?: food)?"
)


def declines_checkout(text):
    """Only a complete refusal can bypass ingredient extraction."""
    return bool(
        re.fullmatch(
            r"(?:(?:no|nope|nahi|stop|please|thanks|thank you|never mind)[,;.! ]+)*"
            r"(?:no|nope|nahi|stop|never mind|cancel (?:the )?checkout|"
            r"(?:do not|don't|never) (?:place|confirm|submit|send|process|finalize|order|checkout|check out|proceed|go ahead|go through|continue|go forward|buy|pay)(?: with)?"
            r"(?: (?:it|that|this|(?:(?:my|the|this|that) )?order))?)"
            r"(?:[, ]+(?:please|yet|now|thanks|thank you|for now))*",
            text,
        )
    )


def normalize_preferences(text):
    text = text.replace("’", "'")
    # Hindi "bina X ke" and "X ke bina" both scope the exclusion to X.
    # Keep unknown ingredients in the clause for the normal safety check.
    text = re.sub(r"\bbina\s+([\w -]+?)\s+ke\b", r"without \1;", text)
    text = re.sub(r"\b([\w-]+(?: (?:aur|ya) [\w-]+)*) ke bina\b", r"without \1;", text)
    # A request to keep the bag intact is not an ingredient exclusion.
    text = re.sub(
        r"\bwithout (?:changing|editing|modifying|touching|updating|altering) (?:my |the )?(?:bag|cart|order)\b",
        "just browsing",
        text,
    )
    # Keep the exclusion in "no spicy food or peanuts" after extracting heat.
    text = MILD.sub(
        lambda m: (
            "mild"
            + (
                "; avoid "
                if re.match(
                    r"\s*(?:,|and\b|or\b)\s*(?:" + INGREDIENT.pattern + r")",
                    text[m.end() :],
                )
                else ""
            )
        ),
        text,
    )
    text = re.sub(r"\bkeep ([\w -]{1,60}?) out\b", r"avoid \1", text)
    text = re.sub(r"\b(?:do not|don't|dont) want (?!to\b)", "avoid ", text)
    # A qualified yes is an edit, never consent to the previous bill.
    return re.sub(
        r"^(?:yes|yeah|haan|ok|okay)[ ,]+(?:but |and )?(?:please )?(?=make |set |double |swap |replace |remove )",
        "",
        text,
    )


def quantity_edit(text):
    """Parse a complete cart instruction. Never treat a price or ETA as a count."""
    # Hindi focus particles mark a count, not a second dish or price.
    text = re.sub(r"^(?:bas|sirf|just|only) (?=\d+ (?:aur|kam|kar)\b)", "", text)
    relative = re.fullmatch(
        r"(?:please )?(\d{1,2}) (aur|kam)(?: kar(?: do| dena)?)?(?: please)?",
        text,
    )
    if relative:
        return ("add" if relative[2] == "aur" else "subtract"), int(relative[1]), ""
    # Conditional assent can request a fresh quote, never authorize payment.
    # Only strip a leading qualifier if a complete edit follows it.
    text = re.sub(
        r"^(?:yes|ok(?:ay)?|haan|sure|confirm)[ ,]+(?:but )?"
        r"(?:only if|provided(?: that)?|as long as|on (?:the )?condition(?: that)?|if)"
        r"\s+(?:you )?(?=(?:change|make|set|increase|decrease|reduce|update)\b)",
        "",
        text,
    )
    # A contextual preamble may precede a standalone instruction. Do not
    # strip conditions, negation or another cart action from the same turn.
    if re.search(
        r"\b(?:if|unless|provided|would cost|don't|not|never|might|maybe|suppose|imagine|what if)\b",
        text,
    ):
        return None
    # A corrected number supersedes an earlier number only for the same
    # absolute edit. Never silently compose edits on different subjects.
    corrected = re.split(
        r"[.;!,]\s*(?:sorry|correction|actually|rather|i mean)[, ]+", text, maxsplit=1
    )
    if len(corrected) == 2:
        left, right = (quantity_edit(part) for part in corrected)
        if left and right and left[0] == right[0] == "set" and left[2] == right[2]:
            return right
        return None
    clauses = re.split(r"(?:[.;!]\s+|,\s*(?:so|therefore|now)\s+)", text)
    if len(clauses) > 1:
        if re.search(
            r"\b(?:add|remove|swap|order|replace|double|make|change|set|cancel|confirm|yes|wait)\b",
            " ".join(clauses[:-1]),
        ):
            return None
        text = clauses[-1]
    text = re.sub(
        r"\s+(?:and |but )?(?:nothing (?:else|more)|that's (?:all|it)|that is all)$",
        "",
        text,
    )
    text = re.sub(
        r"^(?:(?:actually|please|yes|haan|okay|ok|but|except|and|(?:can|could|would|will) (?:you|we|i)|let's|let us)[, ]+)+",
        "",
        text,
    )
    text = re.sub(r"(?:[, ]+(?:instead|please|now|thanks))+$", "", text)
    text = re.sub(r"\b(?:a pair|a couple)\b", "2", text)
    text = re.sub(r"\b(?:(?:a )?single|one)\b", "1", text)
    text = re.sub(
        r"\b(?:i|we) (?:just |only |actually |now )?(?:need|want|would like)\b",
        "i need",
        text,
    )
    text = re.sub(r"\b(?:just|only) (?=\d)", "", text)
    unit = r"(?:portions?|servings?|plates?|pieces?|items?|units?)"
    units = rf"(?: {unit})?"
    # Sum independently specified portions for a group. Each segment
    # must provide a count and a recipient, not a second dish or a price.
    shares = re.split(r",\s*(?:and )?|\s+(?:and|plus)\s+", text)
    if len(shares) > 1:
        assignments = [
            re.fullmatch(
                r"(\d{1,3})"
                + units
                + r" for (?:me|us|you|them|him|her|(?:my |our |the )?[a-z]+)",
                part,
            )
            for part in shares
        ]
        if all(assignments):
            return "set", sum(int(x[1]) for x in assignments), ""
    # Normalize auxiliary verbs only when the rest is a quantity instruction.
    text = re.sub(
        r"^(?:get|give me|have|add|i need) (?=another |additional |extra )", "", text
    )
    text = re.sub(
        r"^(?:do|have|get|go with) (?=\d+ (?:in total|total|altogether))", "", text
    )
    number = r"(\d{1,4})"
    same = re.fullmatch(
        r"(?:keep|make|have|get|do) (?:the )?(?:same(?: thing| order| dish)?|this|that|it)(?: but)? for "
        + number
        + r" (?:people|persons?|guests?|of us)",
        text,
    )
    if same:
        return "set", int(same[1]), ""
    relative = re.fullmatch(
        rf"(?:i need |give me )?{number}{units} (more|less|fewer){units} than (?:that|this|before|the current (?:quantity|count))",
        text,
    )
    if relative:
        return ("add" if relative[2] == "more" else "subtract"), int(relative[1]), ""
    # Edits consume the full utterance. Never discard a condition or negation.
    for op, pattern in [
        ("add", rf"(?:another|additional|extra) {number}{units}(?: of (.+))?"),
        (
            "subtract",
            rf"(?:take away|take off|subtract|remove) {number}{units}(?: from (.+))?",
        ),
        ("set", rf"{number} {unit}"),
        (
            "add",
            rf"(?:add |i need |give me )?{number} (?:more|extra|additional){units}(?: of (.+))?",
        ),
        ("subtract", rf"{number} (?:less|fewer){units}(?: of (.+))?"),
        (
            "subtract",
            rf"(?:take|remove|subtract) {number}{units} (?:off|from)(?: (.+))?",
        ),
        (
            "set",
            rf"(?:i need|make (?:it|that|this)(?: to)?|(?:change |set |update )?(?:(?:the|my) )?(?:quantity|count)(?: to)?) {number}{units}(?: in total| total| altogether)?",
        ),
        ("set", rf"{number}{units} (?:in total|total|altogether|kar(?: do| dena)?)"),
    ]:
        m = re.fullmatch(pattern, text)
        if m:
            return op, int(m[1]), (m[2] or "") if m.lastindex == 2 else ""

    # Direction and preposition are independent: raising TO 4 differs from BY 4.
    m = re.fullmatch(
        r"(increase|decrease|reduce|raise|lower|change|set|update|bring|bump|take|cut|drop|move|push|turn|scale)"
        r"(?: (.+?))?(?: (up|down))? (by|to) " + number + units,
        text,
    )
    if m:
        verb, ref, direction, prep, count = m.groups()
        ref = re.sub(r"^(?:the )?quantity of ", "", ref or "")
        if prep == "to":
            return "set", int(count), ref
        if direction is None:
            if verb in {"increase", "raise", "bump"}:
                direction = "up"
            elif verb in {"decrease", "reduce", "lower", "cut", "drop"}:
                direction = "down"
            else:
                return None
        return ("add" if direction == "up" else "subtract"), int(count), ref
    m = re.fullmatch(r"(double|triple|halve) (.+)", text)
    if m:
        return (
            ("divide" if m[1] == "halve" else "multiply"),
            (3 if m[1] == "triple" else 2),
            m[2],
        )
    return None


def selection_count(text):
    """Explicit counts override the count that came with a suggestion."""
    clean = PRICE.sub(" ", SUFFIX_PRICE.sub(" ", ETA.sub(" ", text)))
    match = re.search(
        r"\b(?:add|order|get|take|want|choose|for|select|give me)\s+(\d{1,4}|one)\b"
        r"|\b(\d{1,4}|one)\s+(?:portions?|servings?|plates?|of)\b",
        clean,
    )
    if match:
        count = match[1] or match[2]
        return 1 if count == "one" else int(count)
    return None


def asks_for_summary(text):
    text = re.sub(
        r"^(?:(?:can|could|would|will) you )?(?:please )?(?:remind|tell|show|read back to) (?:me|us)[, ]+(?=what|which)",
        "",
        text,
    )
    if re.fullmatch(
        r"(?:please )?(?:what|which (?:items|dishes|things))"
        r"(?:'s| (?:is|are|remains?|stays?))(?: still| currently| left| remaining)*"
        r" (?:in|inside) (?:(?:my|our|the|this) )?(?:cart|bag|basket)(?: now| currently| right now| please)*",
        text,
    ):
        return True
    return bool(
        re.search(
            r"\b(?:what(?:'s| is) (?:in |inside )?(?:my |the )?(?:bag|cart|bill|total)|"
            r"(?:show|tell|read|check|see|view|give|calculate|how much|what would|what does)\b.*"
            r"\b(?:cart|bag|bill|subtotal|total|breakdown)|(?:current |my |the )?(?:bill|subtotal|total)(?: please)?)$",
            text,
        )
    ) and not re.search(r"\b(?:change|make|set|add|order|increase|reduce)\b", text)


def catalog_details(items, text):
    """Describe only reported ingredients, without making allergy guarantees."""
    labels = sorted({a.replace("_", " ") for i in items for a in i["allergens"]})
    mentioned = sorted({m[0] for m in INGREDIENT.finditer(text)})
    prefix = "Regarding " + ", ".join(mentioned) + ": " if mentioned else ""
    return (
        prefix
        + "Listed allergens: "
        + (", ".join(labels) or "none")
        + ". The menu cannot verify traces or cross-contact."
    )
