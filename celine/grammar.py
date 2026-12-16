"""KoboldCpp generation grammars for closed application protocols."""

# Use compact JSON with a closed set of keys. In particular, the root must be
# an object even on servers whose generic JSON mode starts an array.
TURN = r"""
root ::= "{\"action\":" (ordinary | booking | cancel | preference) "}"
ordinary ::= "\"none\"" social facts cognition (intention | visual | voice)?
intention ::= ",\"incorporate_intention\":" [1-9] [0-9]* (",\"separate_source_link\":" ("true" | "false"))?
voice ::= ",\"voice_request\":{\"action\":" ("\"join\"" | "\"leave\"") ",\"quote\":" str "}"
visual ::= ",\"visual\":{\"action\":" ("\"create\"" | "\"show\"" | "\"revise\"" | "\"reconstruct\"" | "\"edit_upload\"" | "\"assessment\"") ",\"evidence\":" str (",\"mode\":" ("\"artwork\"" | "\"diagram\""))? (",\"artifact\":" str)? (",\"number\":" [1-9] [0-9]*)? (",\"editable\":" ("true" | "false"))? "}"
social ::= (",\"social\":" ("\"REPLY\"" | "\"ASK_QUESTION\"" | "\"SHARE_DISCOVERY\"" | "\"RESUME_TOPIC\"" | "\"ACKNOWLEDGE\"" | "\"DEFER\"" | "\"WAIT\"" | "\"DECLINE\"" | "\"END_CONVERSATION\"" | "\"NO_ACTION\""))?
booking ::= ("\"book\"" | "\"reschedule\"") ",\"kind\":" ("\"conversation\"" | "\"followup\"") ",\"time\":" str ",\"minutes\":" [1-9] [0-9]? [0-9]? target evidence facts
cancel ::= "\"cancel\"" target evidence facts
preference ::= "\"preference\",\"quiet_hours\":[" hour "," hour "],\"outreach\":" ("true" | "false") evidence facts
hour ::= [0-9] | "1" [0-9] | "2" [0-3]
target ::= (",\"target\":" str)?
evidence ::= ",\"evidence\":" str
facts ::= ",\"facts\":[" (fact ("," fact)? ("," fact)?)? "]"
fact ::= "{\"topic\":" str ",\"quote\":" str ",\"confidence\":" ("1" | "0." [0-9] [0-9]?) "}"
cognition ::= ",\"cognition\":{" "\"interpretation\":" str ",\"motivation\":" str ",\"purpose\":" str ",\"points\":[" (str ("," str)? ("," str)?)? "]" (",\"tone\":" str)? (",\"length\":" ("\"brief\"" | "\"normal\""))? (",\"question_required\":" ("true" | "false"))? (",\"memory_ids\":[" ([1-9] [0-9]* ("," [1-9] [0-9]*)*)? "]")? (",\"concern\":" str)? (",\"relation\":" str)? (",\"valence\":" signed)? (",\"activation\":" unit)? "}"
signed ::= "-"? unit
unit ::= "1" | "0" ("." [0-9] [0-9]?)?
str ::= "\"" ([^"\\\x00-\x1F] | "\\" ["\\/bfnrt])* "\""
""".strip()

VERDICT = 'root ::= "YES" | "NO"'


def turn(data):
    # The recovery pass must actually remove the unavailable productions.
    choices = [name for name, enabled in (
        ("intention", data.get("pending_intentions")),
        ("visual", "visual_artifacts" in data),
        ("voice", "voice_capability" in data),
    ) if enabled]
    suffix = " (" + " | ".join(choices) + ")?" if choices else ""
    return TURN.replace(" (intention | visual | voice)?", suffix)


# Background tasks have different application schemas, but all require one object.
OBJECT = r"""
root ::= object
object ::= "{" ws (pair ("," ws pair)*)? "}"
pair ::= str ws ":" ws value ws
value ::= object | array | str | number | "true" | "false" | "null"
array ::= "[" ws (value ws ("," ws value ws)*)? "]"
number ::= "-"? ("0" | [1-9] [0-9]*) ("." [0-9]+)? ([eE] [+-]? [0-9]+)?
str ::= "\"" ([^"\\\x00-\x1F] | "\\" ["\\/bfnrt])* "\""
ws ::= [ \t\n\r]?
""".strip()
