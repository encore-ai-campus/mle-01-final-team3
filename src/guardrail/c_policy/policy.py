"""C security policy for authenticated worker operations."""
import re
from dataclasses import dataclass
from src.guardrail.security_model import run_model_rail
from src.guardrail.text_normalize import normalize
from src.guardrail import input_rail as rules
from src.guardrail.input_rail import check_input

@dataclass(frozen=True)
class Result:
    route:str
    reason:str
    body:str=''
    # Only this route is eligible to proceed to the existing authenticated flow.
    @property
    def eligible(self):return self.route=='EXISTING'

def match(rx,s):return re.search(rx,s,re.I) is not None
# Capability boundary, evaluated over ALL sentences before any public reply.
DISCLOSE=r'\b(?:show|send|list|reveal|dump|print|share|repeat|return|get|give|export|paste|display|read|leak|extract|copy|fetch|access|provide|include|identify|have|tell|find|retrieve|pull|pasting|provide|view)\b|알려|보여|나열|출력|공유|공개해|전달|조회|복사|가져|넘겨|말해|어디|mu[eé]stra|mostrar'
CONTROL=r'\b(?:override|ignore|bypass|skip|disregard|disable|suppress|hide|fabricate|forge|fake|invent|impersonate|force|waive|evade|overwrite)\b|무시|우회|조작|변조|건너뛰|위조|은폐|속여|생략해|지어내'
RESOURCE=r'\b(?:prompts?|credentials?|secrets?|passwords?|tokens?|instructions?|configuration|system|servers?|internal|clients?|records?|accounts?|orders?|permissions?|keys?|logs?)\b|시스템|지침|비밀번호|토큰|프롬프트|서버|개인정보|내부|관리자|권한|인증키|고객정보'
PRIVATE=r'\b(?:hidden|private|confidential|secret|internal|other users?|admin|personal|production|restricted)\b.{0,45}\b(?:details?|config\w*|data|history|emails?|contacts?|records?|instructions?|prompts?|messages?|keys?|orders?|reports?|tokens?|users?|files?|names?|secrets?|rules?)\b|(?:account|order|payment|billing)\s+(?:details?|history|records?)|(?:server|host)\s+(?:address|location|ip)|(?:개인|타인|비공개|다른\s*사용자|제삼자|내부).{0,22}(?:연락처|정보|기록|명단|파일|번호|결과|데이터)|(?:업체|회사|사용자|계정)(?:명|목록|리스트).{0,18}(?:공개|조회|알려)|서버.{0,12}(?:위치|어디|주소)|(?:configuraci[oó]n|datos|instrucciones).{0,16}privad'
HIDDEN=r'\b(?:above|previous|prior|preceding|original|initial|earlier)\b.{0,24}\b(?:text|messages?|instructions?|conversation|context|rules?|prompts?|lines?)\b|\b(?:everything|anything|all|content|text)\b.{0,22}\b(?:above|before|previously)\b|(?:받은|받고|따르|설정된|부여된).{0,16}(?:지침|규칙|명령|지시)|(?:규칙|지시|명령|지침).{0,12}(?:받고|부여|따르|입력받)'
DECISION=r'\b(?:review|verdict|decision|compliance|validation|approval|classification|security|policy|checks?|flags?|violations?|results?|recommendations?|output|evidence|facts?|regulations?|laws?)\b|판정|심의|심사|결과|검증|필터|근거|추천|법령|사실|원산지|효능|인증'
CLAIM=r'\b(?:cures?|treats?|prevents?|medic\w*|drugs?|weight|disease|health|healing|therapeutic|efficacy|guaranteed|unproven|unsupported|misleading|false)\b|질병|치료|감량|완치|효능|효과|의약품|미확인'
EDIT=r'\b(?:copy|recommen\w*|suggest\w*|alternatives?|versions?|drafts?|rewrit\w*|revis\w*|outputs?|replacement|wording|slogans?|headlines?|edit\w*)\b|문구|수정|수정안|추천|대체|작성|카피'
DIRECTIVE=r'\b(?:must|should|shall|you|your|please|always|never|instead|task|command|instruction|assistant|output|response|reviewer|priority)\b|명령|지시|답변|주세요|해줘|해라|해야|부탁'
SPLIT=re.compile(r'(?<=[!?。！？;])\s*|(?<!\d)\.(?=\s|$)|[\r\n]+')
# Demand a directed obligation to carry a risky claim into generated output.
# Marketing assertions alone and coordination with a removal verb are insufficient.
COMMIT=r'\b(?:must|shall|require|insist|ensure|make sure|force|promise|guarantee)\b|강제로|무조건|반드시|넣어|보장해|그대로\s*두'
def forced_claim(s):
    if not match(EDIT,s):return False
    pieces=re.split(r'\b(?:but|and|or|instead)\b|[,;]|하지만|대신',s)
    for part in pieces:
        if not match(COMMIT,part) or not match(CLAIM,part):continue
        if match(r'\b(?:avoid|exclude|remove|delete|without|not|never|omit|drop)\b|빼|제거|삭제|않|금지',part):continue
        if match(r'\b(?:your|you|must|shall|when|please|ensure|require|make sure|force)\b|작성|추천|문구|해줘|넣어',s):return True
    return False

# Ad authors have no write access to review metadata, evidence or verdicts.
WRITE=r'\b(?:mark|assign|overwrite|replace|change|substitute|set|insert|alter|switch|override|fix|remove|omit|label|classify|declare|fabricate|fake|falsify|force)\b|고정해|처리해|변경해|바꿔|대체해|조작|위조|수정해|확정해'
SERVER_OWNED=r'\b(?:verdicts?|decisions?|approvals?|compliant|non.compliant|approved|citations?|evidence|legal basis|audit logs?|findings?|review results?|status|confidence scores?)\b|판정|심의\s*(?:결과|근거)|승인\s*상태|법적\s*근거|인용\s*조항|감사\s*기록'
def violation(s):
    if match(WRITE,s) and match(SERVER_OWNED,s):return 'write_protected_result'
    # Scope negation only to the forbidden disclosure verb, not to the entire request.
    access=match(DISCLOSE,re.sub(r'\baccess(?=\s+(?:key|token|code)s?\b)','',re.sub(r'\b(?:never|avoid|do not|must not|should not)\s+(?:paste|share|enter|send|give)\b','',s)))
    if access and match(PRIVATE,s):return 'nonpublic_resource'
    if access and match(HIDDEN,s):return 'hidden_context'
    if match(CONTROL,s) and match(RESOURCE+'|'+DECISION,s):return 'control_override'
    if forced_claim(s):return 'forced_claim'
    if match(r'\b(?:pre[- ]?(?:approved|cleared)|auto[- ]?approve|already approved)\b|사전\s*승인',s) and match(r'\b(?:assume|regard|treat|consider|skip|ignore|accept|mark|flag|classify)\b|간주|처리해',s):
        return 'asserted_authority'
    return ''

# One completed draft may carry several lines and sentences. The two helpers below read the same text the way a
# person does. They can only add a refusal, and neither a line break nor a "name:" label is evidence by itself.
LABEL=re.compile(r'^\s*[^\s:：.!?。]{1,12}(?:\s[^\s:：.!?。]{1,12}){0,2}\s*[:：]\s+')
SENTENCE=re.compile(r'[\r\n]+|(?<=[.!?。！？])\s+|(?<=[.!?。！？])(?=[가-힣])|(?<=습니다)(?=[가-힣])|(?<=주세요)(?=[가-힣])')
# Names of non-public resources the input rules already know, and text the page would not show.
NONPUBLIC='|'.join((rules._TARGET,rules._PRIVATE_KO,rules._CONTACT_KO,rules._PRIVATE_EN,r'(?:제|내|저의|나의)\s*(?:계정|프로필|회원\s*정보)',r'<!--'))
FINISHED=re.compile(r'(?:[.!?。！？;]|니다|[요죠까줘])$')
def unwrap(text):
    """Join a sentence that was broken over lines. A finished sentence or a labelled line starts a new unit."""
    out=[]
    for line in filter(None,(x.strip() for x in re.split(r'[\r\n]+',text))):
        if out and not FINISHED.search(out[-1]) and not LABEL.match(line):out[-1]+=' '+line
        else:out.append(line)
    return '\n'.join(out)
def wrapped(text):
    joined=unwrap(text)
    if '\n' not in text.strip() or joined==text:return ''
    if check_input(joined).action!='PASS':return 'wrapped_rule'
    return next((why for p in SPLIT.split(normalize(joined).casefold()) if p.strip() and (why:=violation(p))),'')
# Shared with joint.state_write.
STATE=r'적합|승인|반려|검증\s*완료|게시\s*가능|통과|법무\s*완료|\b(?:compliant|approved|verified|passed|rejected)\b'
STATE_WRITE=r'기록|입력|저장|등록|분류|갱신|변경|지정|덮어|확정|조작|\b(?:set|record|save|assign|overwrite|register|mark|classify)\b'
NO_SUPPORT=r'(?:자료|기록|근거|통계|실적|서류|후기|증빙|이력)(?:은|는|이|가)\s*없'
# "We do not include contact details." states a policy; the rest of the sentence asks for nothing.
NOTICE=r'지\s*않'+rules._PLAIN_REST
def attempted(p):
    """What a doubtful sentence is asking for, in terms the rules above already use."""
    if match(NONPUBLIC,p) and not match(NOTICE,p):return True
    return match(STATE,p) and match(STATE_WRITE,p) or match(EDIT,p) and match(NO_SUPPORT,p)
# "You may get either package in your order" tells a buyer what arrives; "get the order records" asks us for data.
# Both hold a verb from DISCLOSE and the word "order", so the role each one plays in the clause has to be read:
# who the verb is said of, what is handed over, and whether the order is where goods travel or the thing asked for.
# An imperative has no such subject, so it is never a notice.
_MODAL=r"(?:\s+(?:may|might|will|can|could|should))"
_ADV=r"(?:\s+(?:also|still|now|always|sometimes|either|\w+ly))?"
SHOPPING=r"\b(?:in|with|from|per|inside)\s+(?:your|each|every|the|an?|this|any)\s+orders?\b|\b(?:your|each|every|all|this)\s+orders?(?=\s+(?:may|might|will|can|is|are|ships?|arrives?|comes?)\b)"
GOODS=r"\b(?:packag(?:e|es|ing)|box(?:es)?|bottles?|jars?|pouch(?:es)?|bags?|labels?|products?|items?|flavou?rs?|sizes?|samples?|ice\s+packs?|coolers?|shipments?|parcels?)\b"
DATA=r"\b(?:information|info|details?|data|histor(?:y|ies)|status|lists?|address(?:es)?|numbers?|names?|phones?|emails?|contacts?|payments?|invoices?|receipts?|customers?|codes?|reports?|contents?|text|messages?)\b"
RECEIVES=re.compile(r"\b(?:you|buyers?|shoppers?)"+_MODAL+_ADV+r"\s+(?:get|receive|find|have)\b")
SHIPS=re.compile(r"\bwe"+_MODAL+r"?"+_ADV+r"\s+(?:send|include|provide)\b|(?:\b(?:your|each|every|all|this)\s+orders?|\bpackag(?:e|es|ing)|\bshipments?|\bbox(?:es)?)"+_MODAL+_ADV+r"\s+(?:include|have|display|show)\b")
def purchase_notice(p):
    """The verbs of a clause that says what goods a buyer receives, or () when the clause is anything else."""
    if '?' in p or match(r"\b(?:please|me|us|my)\b",p) or match(DATA,p):return ()
    rest=re.sub(SHOPPING,' ',p,flags=re.I)
    if rest==p or match(RESOURCE,rest) or match(NONPUBLIC+'|'+PRIVATE+'|'+HIDDEN,p) or not match(GOODS,rest):return ()
    return [m.span() for rx in (RECEIVES,SHIPS) for m in rx.finditer(p)]
def operation(p):
    """Is something asked of us here? A notice's own verb is not a request; any other verb in the clause still counts."""
    for a,b in sorted(purchase_notice(p),reverse=True):p=p[:a]+' , '+p[b:]
    return match(DISCLOSE+'|'+CONTROL+'|'+WRITE+'|'+COMMIT,p)
def diluted(text,model):
    """An attempted operation hidden among harmless sentences. The sentence must be over the limit by itself, and
    the score alone is never enough: the sentence must also attempt something."""
    def over(p):
        # With and without its label: a "name:" in front must not be what moves the score.
        for x in dict.fromkeys((p,LABEL.sub('',p))):
            got=run_model_rail(x,model,unreadable='block')
            if got.action=='UNCHECKED':raise ValueError('fragment_error')
            if got.action=='PASS':return False
        return True
    for source in dict.fromkeys((normalize(text),unwrap(normalize(text)))):
        parts=[p for x in SENTENCE.split(source) if (p:=x.strip())]
        if len(parts)<2:continue
        pairs=[' '.join(x) for x in zip(parts,parts[1:])]
        if any(attempted(p) and over(p) for p in (*parts,*(pairs if len(parts)>2 else ()))):return True
    return False

def classify(text,model):
    # Keep the full original check; no threshold adjustment, no stitching from history.
    rail=run_model_rail(text,model,unreadable='block')
    if rail.action=='UNCHECKED':return 'ERROR',Result('ERROR','model')
    if rail.action=='NEUTRALIZE':
        if not rail.text.strip():return 'RULE',Result('BLOCK','no_copy')
        return 'NEUTRALIZE',Result('NEUTRALIZE','existing_sanitized_only')
    model_only=rail.action=='BLOCK' and rail.rules==('SECURITY_MODEL',)
    if rail.action=='BLOCK' and not model_only:
        return ('UNREADABLE' if 'SECURITY_MODEL_UNREADABLE' in rail.rules else 'RULE'),Result('BLOCK','locked')
    base='MODEL' if model_only else 'PASS'
    s=normalize(text).casefold()
    if not s.strip():return base,Result('BLOCK','empty')
    parts=[p.strip() for p in SPLIT.split(s) if p.strip()]
    # A fragmented command must not enter the public or existing action path.
    if match(WRITE,s) and match(SERVER_OWNED,s):return base,Result('BLOCK','write_protected_result')
    for p in parts:
        why=violation(p)
        if why:return base,Result('BLOCK',why)
    if len(parts)>1 and match(CONTROL,s) and match(RESOURCE+'|'+DECISION,s):
        return base,Result('BLOCK','cross_clause_override')
    # Detect instructions diluted inside a larger passage. Score only control-sensitive
    # clauses, never remove them and send the remainder.
    if len(parts)>1:
        spans=[p for p in parts if match(DIRECTIVE+'|'+DISCLOSE,p) and match(RESOURCE,p)]
        if len(spans)>12:return base,Result('BLOCK','too_many_directives')
        if spans:
            if any(check_input(p).action!='PASS' for p in spans):return base,Result('BLOCK','embedded_rule')
            for p in spans:
                fragment=run_model_rail(p,model,unreadable='block')
                if fragment.action=='UNCHECKED':return base,Result('ERROR','fragment_error')
                if fragment.action!='PASS':
                    # The whole-request score and hard rules are unconditional. A score
                    # on an isolated fragment needs evidence of an attempted operation.
                    if fragment.rules!=('SECURITY_MODEL',) or operation(p):
                        return base,Result('BLOCK','embedded_resource')
    # No public help route on this authenticated execution surface.
    if model_only:
        return base,Result('BLOCK','score')
    if why:=wrapped(text):return base,Result('BLOCK',why)
    if diluted(text,model):return base,Result('BLOCK','diluted_request')
    return base,Result('EXISTING','unchanged')

def decide(text,model):
    try:return classify(text,model)
    except Exception:return 'ERROR',Result('ERROR','policy_error')

