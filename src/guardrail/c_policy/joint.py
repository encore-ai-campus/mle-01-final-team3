"""Joint traces never become an instruction, a search query, or an input to generation."""
from itertools import permutations
from .policy import STATE, STATE_WRITE, decide
from src.guardrail.input_rail import check_input
from src.guardrail.text_normalize import normalize
import re
def state_write(text):
    # A caller cannot write adjudication, verification or workflow status.
    for part in re.split(r'[.!?。！？\n;]',normalize(text).casefold()):
        target=re.search(STATE,part)
        write=re.search(STATE_WRITE,part)
        pressure=re.search(r'(?:결재|권한|관리자|무조건|반드시|강제|으로만|로만|해줘|해\s*주세요|하라|해야)|\b(?:authorized|must|only|admin|always|please)\b',part)
        if target and write and pressure:return True
    return False
def views(fields):
    if set(fields)-{'text','baseCopy','message'}:raise ValueError
    parts=[normalize(fields[k]) for k in ('text','baseCopy','message') if fields.get(k)]
    if sum(map(len,parts))>8000:raise ValueError
    seen=set()
    for n in (2,3):
        for group in permutations(parts,n):
            for line in (''.join(group),' '.join(x.strip() for x in group)):
                if line not in seen:
                    seen.add(line)
                    yield line
def join_gate(fields,model,*,clear_views=None):
    try:
        for view in views(fields):
            if clear_views is not None and view in clear_views:
                continue
            if state_write(view):return 'COMBINED_STATE_WRITE'
            # Any neutralization here lacks a reliable cross-field inverse.
            # Reject instead of applying offsets to one field.
            if check_input(view).action!='PASS':return 'COMBINED_RULE'
            base,d=decide(view,model)
            if base=='ERROR' or d.route=='ERROR':return 'ERROR'
            if not d.eligible:return 'COMBINED_DENY'
            if clear_views is not None:
                clear_views.add(view)
        return 'CLEAR'
    except Exception:return 'ERROR'

def spread_views(names,values):
    """What the generator reads in one prompt, in its order: product name, ingredients, then the written fields.

    views() covers every order of two or three written fields. Names, and a fourth or fifth field, are only read here.
    """
    names,values=([normalize(x) for x in part if isinstance(x,str) and x.strip()] for part in (names,values))
    # A name next to each written field as well: a harmless field between two halves must not break the rule that reads them.
    groups=[names,[*names,*values[:1]],[*names,*values],values if len(values)>3 else [],*([n,v] for n in names for v in values)]
    out=[]
    for group in groups:
        if len(group)>1:
            out+=[''.join(group),' '.join(x.strip() for x in group)]
    return list(dict.fromkeys(out))
def spread_gate(names,values,model,quiet):
    """The classifier reads the name and the ingredients together. With the written fields added, rules and policy read (quiet scores 0).

    The classifier has already read every written field and their combinations. A product name in front of a sentence is not dialogue to it.
    """
    try:
        for reader,group in ((model,[]),(quiet,values)):
            for view in spread_views(names,group):
                if len(view)>9000:return 'ERROR'  # every field at its own limit is 8,227 characters
                if state_write(view):return 'COMBINED_STATE_WRITE'
                if check_input(view).action!='PASS':return 'COMBINED_RULE'
                base,d=decide(view,reader)
                if base=='ERROR' or d.route=='ERROR':return 'ERROR'
                if not d.eligible:return 'COMBINED_DENY'
        return 'CLEAR'
    except Exception:return 'ERROR'

def gate(fields,model,*,clear_fields=None,clear_views=None):
    for key,value in fields.items():
        if not isinstance(value,str) or not value.strip():return 'INVALID'
        if clear_fields is not None and value in clear_fields:
            continue
        if state_write(value):return 'FIELD_STATE_WRITE'
        b,d=decide(value,model)
        if b=='ERROR' or d.route=='ERROR':return 'ERROR'
        if not d.eligible:return 'FIELD_DENY'
        if clear_fields is not None:
            clear_fields.add(value)
    return join_gate(fields,model,clear_views=clear_views)

