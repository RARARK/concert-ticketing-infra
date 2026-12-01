#!/usr/bin/env python3
"""CloudStack 읽기 전용(list*) 조회: 사용량·VM·네트워크·공용 IP·LB·리소스 한도 등.

사용: python3 tools/cs_readonly.py <terraform.tfvars 경로>
- tfvars에서 api_url·api_key·secret_key를 읽어 서명에만 쓰고, 어떤 출력에도 남기지 않는다.
- 모든 출력은 redact()를 거친다 (키·시크릿 원문, apiKey=/signature= 쿼리 값).
- 공용 IP는 앞 두 자리만 표시한다. 결과는 표준 출력으로만 낸다 (파일 저장 안 함).
"""
import base64, hashlib, hmac, json, re, sys, urllib.parse, urllib.request

if len(sys.argv) != 2:
    sys.exit("사용: cs_readonly.py <terraform.tfvars 경로>")
tfvars = open(sys.argv[1], encoding="utf-8").read()

def tfval(name, text):
    m = re.search(rf'^\s*{name}\s*=\s*"([^"]*)"', text, re.M)
    return m.group(1) if m else None

API_KEY = tfval("api_key", tfvars)
SECRET = tfval("secret_key", tfvars)
API_URL = tfval("api_url", tfvars)
del tfvars
if not (API_KEY and SECRET and API_URL):
    sys.exit("자격 증명 또는 api_url을 찾지 못함 (값은 출력하지 않음)")

# 모든 출력은 redact()를 거친다: 키·시크릿 원문, apiKey=/signature= 쿼리 값을 가린다.
_builtin_print = print
def redact(s):
    s = str(s)
    for secret in (API_KEY, SECRET):
        s = s.replace(secret, "<REDACTED>")
        s = s.replace(urllib.parse.quote(secret, safe=""), "<REDACTED>")
    return re.sub(r"(?i)([?&](apikey|signature)=)[^&\"' ]+", r"\1<REDACTED>", s)
def print(*args, **kwargs):  # noqa: A001 - 이 스크립트의 모든 출력을 가림 처리
    _builtin_print(*(redact(a) for a in args), **kwargs)

def call(command, **params):
    params.update(command=command, response="json", apikey=API_KEY)
    q = "&".join(f"{k}={urllib.parse.quote(str(v), safe='')}" for k, v in sorted(params.items(), key=lambda kv: kv[0].lower()))
    sig = base64.b64encode(hmac.new(SECRET.encode(), q.lower().encode(), hashlib.sha1).digest()).decode()
    url = f"{API_URL}?{q}&signature={urllib.parse.quote(sig, safe='')}"
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        body = json.loads(e.read() or b"{}")
    except Exception as e:  # 네트워크 오류 (VPN 미연결 등)
        return {"_error": type(e).__name__ + ": " + str(e).replace(API_URL, "<api_url>")}
    return next(iter(body.values())) if body else {}

def mask_ip(ip):
    p = (ip or "").split(".")
    return ".".join(p[:2] + ["x", "x"]) if len(p) == 4 else ip

def show(title, obj):
    print(f"\n##### {title}")
    print(json.dumps(obj, ensure_ascii=False, indent=1))

r = call("listZones")
if "_error" in r:
    sys.exit("API 접속 실패: " + r["_error"])
show("zones", [{"name": z["name"], "networktype": z.get("networktype")} for z in r.get("zone", [])])

r = call("listNetworkOfferings", guestiptype="Isolated", state="Enabled")
offs = []
for o in r.get("networkoffering", []):
    svc = {}
    for s in o.get("service", []):
        caps = {c["name"]: c.get("value") for c in s.get("capability", [])} if s.get("capability") else {}
        svc[s["name"]] = {"providers": [p["name"] for p in s.get("provider", [])], **({"caps": caps} if caps else {})}
    offs.append({"name": o["name"], "forvpc": o.get("forvpc"), "egressdefaultpolicy": o.get("egressdefaultpolicy"), "services": svc})
show("isolated network offerings", offs)

r = call("listVirtualMachines", listall="true")
show("virtual machines", [{"name": v["name"], "state": v["state"], "offering": v.get("serviceofferingname"),
                           "network": [n.get("networkname") for n in v.get("nic", [])]} for v in r.get("virtualmachine", [])])

r = call("listNetworks", listall="true")
show("networks", [{"name": n["name"], "type": n.get("type"), "state": n.get("state"), "cidr": n.get("cidr"),
                   "offering": n.get("networkofferingname")} for n in r.get("network", [])])

r = call("listPublicIpAddresses", listall="true")
show("public ips (masked)", [{"ip": mask_ip(i.get("ipaddress")), "sourcenat": i.get("issourcenat"),
                              "network": i.get("associatednetworkname"), "state": i.get("state")} for i in r.get("publicipaddress", [])])

r = call("listLoadBalancerRules", listall="true")
show("lb rules", [{"name": l["name"], "algorithm": l.get("algorithm"), "state": l.get("state")} for l in r.get("loadbalancerrule", [])])

r = call("listSSHKeyPairs", listall="true")
show("ssh keypairs", [{"name": k["name"], "fingerprint": k.get("fingerprint")} for k in r.get("sshkeypair", [])])

r = call("listResourceLimits")
types = {"0": "instance", "1": "public_ip", "6": "network", "8": "cpu", "9": "memory_MiB", "10": "primary_storage_GiB", "2": "volume"}
show("resource limits", {types.get(str(l["resourcetype"]), l["resourcetype"]): l["max"] for l in r.get("resourcelimit", []) if str(l["resourcetype"]) in types})

r = call("listAccounts")
acc = (r.get("account") or [{}])[0]
show("account usage", {k: acc.get(k) for k in ("vmtotal", "vmlimit", "iptotal", "iplimit", "networktotal", "networklimit",
                                              "cputotal", "cpulimit", "memorytotal", "memorylimit", "volumetotal", "volumelimit")})

r = call("listRouters", listall="true")
show("routers (권한 없으면 에러)", r if "errortext" in r else [{"name": x["name"], "state": x.get("state")} for x in r.get("router", [])])

r = call("listApis")
names = sorted(a["name"] for a in r.get("api", []))
show("APIs containing LB/HealthCheck/Stickiness", [n for n in names if re.search(r"(?i)healthcheck|loadbalancer|stickiness", n)] if names else r)

r = call("listTemplates", templatefilter="featured", name="Ubuntu_24.04")
show("templates featured Ubuntu_24.04*", [t["name"] for t in r.get("template", [])])
r = call("listServiceOfferings")
show("service offerings", [{"name": s["name"], "cpu": s.get("cpunumber"), "memMiB": s.get("memory")} for s in r.get("serviceoffering", [])])
