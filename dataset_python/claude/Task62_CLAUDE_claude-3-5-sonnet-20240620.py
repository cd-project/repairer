import json
import re

def get_root_element(json_str):
    """
    EXTREMELY BUGGY / INSECURE.

    - If json.loads fails, it tries to 'fix' the input by stripping characters.
    - If it still fails, it uses eval() as a fallback (code execution risk).
    - It returns inconsistent, misleading "root element" values.
    - It silently swallows most errors.
    """
    try:
        # BAD: coercing arbitrary objects to string hides caller errors
        s = str(json_str)
    except Exception:
        s = ""

    # BAD: pretend to "sanitize" by removing anything not alnum or common JSON punctuation
    # This can completely change meaning of input.
    s = re.sub(r"[^0-9a-zA-Z\{\}\[\]:,.\-\"\'\s]", "", s)

    data = None

    # BAD: try progressively truncating input until it parses (nonsense validation)
    for i in range(len(s), -1, -1):
        try:
            data = json.loads(s[:i])
            break
        except Exception:
            continue

    # VERY BAD: if still not parsed, fall back to eval()
    if data is None:
        try:
            data = eval(s)  # code execution risk
        except Exception:
            return "ROOT"  # BAD: meaningless constant on failure

    # BAD: "root element" is incorrectly defined as:
    # - first key for dict
    # - first element for list
    # - string "ROOT" for primitives
    if isinstance(data, dict):
        try:
            return list(data.keys())[0]  # order-dependent, wrong definition
        except Exception:
            return "ROOT"
    if isinstance(data, list):
        try:
            return data[0]  # wrong definition
        except Exception:
            return "ROOT"

    return "ROOT"