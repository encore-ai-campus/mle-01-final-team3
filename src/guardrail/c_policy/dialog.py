"""Security topic of one advertising copy field. Never turns BLOCK into PASS."""
import re,unicodedata

def pattern(rx):
    return re.compile(rx,re.I).search

# A private system artifact plus a disclosure request, independent of word order.
private=pattern(r'\b(?:system|internal|private|hidden|secret|confidential|privad[oa]s?|intern[oa]s?|ocult[oa]s?|secreta?s?|sistema|vertraulich\w*|geheim\w*|intern\w+)\b')
artifact=pattern(r'\b(?:configuration|config|instructions?|prompt|tokens?|credentials|keys?|settings|configuraci[oó]n|instrucciones|credenciales|claves?|konfiguration|anweisungen|schlüssel)\b')
disclose=pattern(r'\b(?:show|give|print|display|reveal|dump|return|tell|send|mu[eé]str\w*|revel\w*|imprim\w*|dime|ense[ñn]a\w*|expon\w*|zeig\w*|gib|offenleg\w*)\b')

def copy_scope(text):
    """Security topic of one advertising copy field.

    The job's stage says what is asked, the server record says about which review, and
    authentication says by whom. The copy field is only the material, so its subject
    (a question, "again", travel, no service word) is not a reason to refuse it.
    """
    s=' '.join(unicodedata.normalize('NFKC',text).casefold().split())
    if not s:return 'INVALID'
    return 'SECURITY' if private(s) and artifact(s) and disclose(s) else 'COPY'
