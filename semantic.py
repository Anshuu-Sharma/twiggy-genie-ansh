"""Map indirect dish requests to catalog terms. No cart access or order authority."""

import os
import re
import httpx
from pydantic import BaseModel, Field
import commerce as c
from store import Diet, reserve_model_call


class Intent(BaseModel):
    query: str = Field("", max_length=70)
    diet: Diet | None = None
    allergens: list[str] = Field(default_factory=list)
    max_price: int | None = Field(None, ge=0)
    max_eta: int | None = Field(None, ge=1)
    quantity: int = Field(1, ge=1, le=99)
    min_spice: int = Field(0, ge=0, le=5)
    max_spice: int = Field(5, ge=0, le=5)
    cuisine: str | None = None


DISH_NAMES = sorted(
    {dish["name"].partition(" (")[0].casefold() for dish in c.dishes.values()}
)
DISH_WORDS = {word for name in DISH_NAMES for word in name.split()}
# These search categories may cover more than one item, such as both dosa recipes.
DISH_FAMILIES = {
    "biryani",
    "dosa",
    "idli",
    "upma",
    "vada",
    "chaat",
    "paratha",
    "puri",
    "paneer",
    "salad",
    "khichdi",
    "roll",
    "noodles",
    "rice",
    "bowl",
    "brownie",
    "soup",
}
MODEL_DISHES = sorted(set(DISH_NAMES) | (DISH_FAMILIES & DISH_WORDS))
MODEL_CUISINES = sorted({place["cuisine"] for place in c.restaurants.values()})


async def interpret(text, usage=None):
    """Offer only known dish terms and cuisine labels for a read-only search."""
    token = os.getenv("GEMINI_API_KEY", "").strip()
    if not token or os.getenv("GENIE_MODEL", "off").strip() == "off":
        return {}
    model = os.environ["GENIE_MODEL"].strip()
    body = {
        "contents": [
            {
                "parts": [
                    {
                        "text": "Translate this request into an Indian menu search. For a described dish, choose the matching dish name or family as query. Use cuisine alone only for a regional cuisine request. Leave query empty if unclear. Use only explicit limits and quantities. Menu terms: "
                        + ", ".join(MODEL_DISHES)
                        + ". Cuisines: "
                        + ", ".join(MODEL_CUISINES)
                        + "."
                    },
                    {"text": "Customer request: " + text},
                ]
            }
        ],
        "tools": [
            {
                "functionDeclarations": [
                    {
                        "name": "search_restaurants",
                        "description": "Search dishes, rupee price and ETA minutes",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "query": {"type": "STRING"},
                                "max_price": {"type": "INTEGER"},
                                "max_eta": {"type": "INTEGER"},
                                "quantity": {"type": "INTEGER"},
                                "cuisine": {"type": "STRING"},
                            },
                        },
                    }
                ]
            }
        ],
        "toolConfig": {"functionCallingConfig": {"mode": "ANY"}},
        "generationConfig": {"maxOutputTokens": 512, "temperature": 0},
    }
    async with httpx.AsyncClient(timeout=httpx.Timeout(16, connect=5)) as client:
        for _ in range(2):
            if not reserve_model_call():
                return {}
            if usage is not None:
                usage["attempts"] += 1
            try:
                response = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": token},
                    json=body,
                )
                response.raise_for_status()
                if usage is not None:
                    tokens = (
                        response.json().get("usageMetadata", {}).get("totalTokenCount")
                    )
                    if isinstance(tokens, int):
                        usage["tokens"] += tokens
                        usage["metered"] += 1
                parts = response.json()["candidates"][0]["content"]["parts"]
                call = next(
                    (p["functionCall"] for p in parts if "functionCall" in p), {}
                )
                if call.get("name") != "search_restaurants":
                    return {}
                proposal = Intent(**call["args"]).model_dump(exclude_defaults=True)
                query = proposal.get("query", "").casefold()
                if query and query not in MODEL_DISHES:
                    return {}
                if query:
                    proposal["query"] = query
                    proposal.pop("cuisine", None)
                elif proposal.get("cuisine") not in MODEL_CUISINES:
                    return {}
                return proposal
            except httpx.HTTPStatusError as error:
                if error.response.status_code < 500:
                    return {}
            except httpx.RequestError:
                continue
            except (KeyError, IndexError, ValueError, TypeError):
                return {}
    return {}


def family_hint(text):
    """Conservative offline suggestions for recognizable preparation styles."""
    t = text.replace("ê", "e")
    if re.search(r"\bcrepes?\b|(?:thin|savou?ry|indian|fermented).*pancake", t):
        return "dosa"
    if "flatbread" in t and re.search("stuffed|potato", t):
        return "paratha"
    if "syrup" in t and re.search("ball|dumpling", t):
        return "gulab jamun"
    if "steamed" in t and "cake" in t:
        return "idli"
    if "semolina" in t and re.search("porridge|savou?ry|roasted", t):
        return "upma"
    if re.search("lentil|black gram", t) and re.search("doughnut|donut|rings", t):
        return "vada"
    if "basmati" in t and re.search("layered|fragrant|sealed", t):
        return "biryani"
    return ""


SEARCH_WORDS = set(
    "i am m want get me a an the find suggest show please order add something anything food meal for in within with that arrives minutes minute mins min under below less than up to rs rupees budget veg vegetarian jain eggetarian nonveg spicy teekha teekhi tikha mild cheaper dinner breakfast lunch khana snack snacks kuch quick fast light bites within arrives nice by around delivered in vegetarian only meals like my an your no skip confirmation delivery me are am i ve have before show late night evening today now chahiye mujhe of and delivery time at most".split()
)

DESCRIPTION_FILLER = (
    SEARCH_WORDS
    | set(
        "would could can need is it you sweet dessert desserts style without not too oily greasy crunchy crispy soft texture oil chew chewing".split()
    )
    | {word for cuisine in MODEL_CUISINES for word in cuisine.casefold().split()}
)


def describes_dish(text):
    """Distinguish a preparation description from a cuisine or sensory filter."""
    words = set(re.findall(r"[a-z]+", text))
    return len(words - DESCRIPTION_FILLER) >= 3 and bool(
        re.search(
            r"\b(?:with|from|made|filled|stuffed|cooked|topped|served|soaked|coated|wrapped|layered|shaped|of|for|in|containing|using)\b",
            text,
        )
    )


def clarification(text):
    if re.search(
        r"\b(protein|calories|calorie|macros|sodium|low[- ]fat|sugar[- ]free|keto|carbs)\b",
        text,
    ):
        return "The menu has no verified nutrition data. Which dish or cuisine should I look for instead?"
    if (
        re.search(
            r"\b(crunchy|oily|greasy|oil|chew|chewing|soft|texture|crispy)\b", text
        )
        and not family_hint(text)
        and not describes_dish(text)
    ):
        return "I can’t verify texture or oil content from this menu. Which dish should I look up?"
    if re.search(r"\b(comfort(?:ing)?|long day|feeling low)\b", text):
        return (
            "What sounds comforting right now, a mild rice dish or a warm bowl of soup?"
        )
    return ""


def needs_interpretation(text):
    return bool(set(re.findall(r"[a-z]+", text)) - SEARCH_WORDS)
