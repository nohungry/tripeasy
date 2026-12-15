"""secret 樣式的單一來源：check_secrets.py（掃描）與 tests/secret_mask.py（遮蔽）共用。只用標準庫。"""
import fnmatch
import re

B64 = r"A-Za-z0-9_\-"

# 規則名稱 -> 編譯後的 regex。JWT 以 eyJ 開頭（base64url 的 '{"'），不要求完整三段，
# 長度門檻 20 字元（含 eyJ）：截斷的 token 也抓，一般文字不會出現這麼長的 eyJ 開頭 base64url 字串。
RULES = {
    "jwt": re.compile(rf"(?<![{B64}])eyJ[{B64}]{{17,}}(?:\.[{B64}]*){{0,2}}"),
    # Bearer 後面至少 20 字元且含數字或 '.'；***、<redacted>、<JWT... 的首字不在字元集內，不會命中
    "bearer": re.compile(r"(?i)\bBearer\s+(?=[A-Za-z0-9._~+/=\-]*[0-9.])[A-Za-z0-9._~+/=\-]{20,}"),
    "private-key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "sendgrid": re.compile(rf"\bSG\.[{B64}]{{16,}}\.[{B64}]{{16,}}"),
    "google-client-secret": re.compile(rf"\bGOCSPX-[{B64}]{{10,}}"),
}

ALLOW_MARK = "secret-scan: allow"

# 檔名規則（fnmatch，比對 basename）；.env.example 之類的 *.example 放行
FILENAME_RULES = {
    "env-file": [".env", ".env.*"],
    "pem-file": ["*.pem"],
    "key-file": ["*.key"],
}


def filename_rule(path: str):
    """回傳違反的檔名規則名稱，沒有則 None。"""
    base = path.replace("\\", "/").rsplit("/", 1)[-1]
    if base.endswith(".example"):
        return None
    for rule, patterns in FILENAME_RULES.items():
        if any(fnmatch.fnmatchcase(base, p) for p in patterns):
            return rule
    return None


def scan_line(line: str):
    """回傳 [(規則名稱, 命中字串)]；行內含放行標記則回傳空。"""
    if ALLOW_MARK in line:
        return []
    hits = []
    for name, rx in RULES.items():
        for m in rx.finditer(line):
            hits.append((name, m.group()))
    return hits


# saferepr 會把過長的 repr 截成「頭...尾」；JWT 命中頭段後，緊接著的省略號與尾段也一起遮掉。
# 不放進 RULES["jwt"]：掃描器要的是 JWT 本身，不是它後面的內容。（jwt 的 regex 可能已吃掉 1～2 個點，所以用 {1,3}）
_JWT_WITH_ELLIPSIS_TAIL = re.compile(RULES["jwt"].pattern + rf"(?:\.{{1,3}}[{B64}.]+)?")


# 頭段已被截掉或不足 20 字元時，saferepr 的結果只剩「...<尾段>」：省略號後面緊接 24 字元以上的 base64url 長串
# （可含 . 分段），且同時含數字與大寫字母（隨機 base64 幾乎必然，一般識別字、路徑、英文句子不會）就整段遮掉。
_ELLIPSIS_TAIL = re.compile(rf"\.\.\.(?=[{B64}.]{{24}})(?=[{B64}.]*[0-9])(?=[{B64}.]*[A-Z])[{B64}]+(?:\.[{B64}]+)*")
# 殘留的短 eyJ 頭段（5～16 字元，沒達到 jwt 規則的 20 字元門檻）：後面接省略號或已遮蔽的尾段時遮掉，連同省略號／*** 之後相連的 base64url 與 . 字元
_SHORT_JWT_HEAD = re.compile(rf"(?<![{B64}])eyJ[{B64}]{{5,16}}(?:\.\.\.|\*\*\*)[{B64}.]*")


def scrub(text: str) -> str:
    """把 Bearer token 與 JWT 樣式字串換成 ***（含截斷的，連同截斷後的尾段與殘留的短頭段）。"""
    text = RULES["bearer"].sub("Bearer ***", text)
    text = _JWT_WITH_ELLIPSIS_TAIL.sub("***", text)
    text = _ELLIPSIS_TAIL.sub("***", text)
    return _SHORT_JWT_HEAD.sub("***", text)
