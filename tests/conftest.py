"""Keep unit tests isolated from the developer's local provider and database."""

import os

os.environ["GENIE_MODEL"] = "off"
os.environ["GEMINI_API_KEY"] = ""
os.environ["DATABASE_URL"] = ""
