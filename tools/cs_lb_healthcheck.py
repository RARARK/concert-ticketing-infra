#!/usr/bin/env python3
"""CloudStack LB 헬스체크 정책 도구 (provider 0.5.0 미지원 자원 → API로 관리).

사용:
  cs_lb_healthcheck.py <tfvars> spec                         createLBHealthCheckPolicy 파라미터 명세 조회
  cs_lb_healthcheck.py <tfvars> list   [--rule <LB 규칙 이름>]  LB 규칙과 걸린 헬스체크 정책 조회
  cs_lb_healthcheck.py <tfvars> create --rule <이름> --pingpath /healthz --interval 5 --timeout 2 \
                                       --unhealthy 2 --healthy 2 [--yes]
  cs_lb_healthcheck.py <tfvars> delete --rule <이름> [--yes]   그 규칙의 정책을 모두 삭제
  공통 옵션: --save <파일>  응답 원문(가림 처리 후)을 JSON으로 저장 (저장소 안이면 .gitignore된 경로만)

- create/delete는 --yes가 없으면 보낼 요청 내용만 출력하고 실행하지 않는다 (dry-run).
- 키·시크릿은 tfvars에서 읽어 서명에만 쓴다. 모든 출력·저장 내용은 redact()를 거친다.
"""
import argparse, base64, hashlib, hmac, json, re, sys, time, urllib.error, urllib.parse, urllib.request


def tfval(name, text):
    m = re.search(rf'^\s*{name}\s*=\s*"([^"]*)"', text, re.M)
    return m.group(1) if m else None


class CS:
    def __init__(self, tfvars_path):
        text = open(tfvars_path, encoding="utf-8").read()
        self.key, self.secret, self.url = tfval("api_key", text), tfval("secret_key", text), tfval("api_url", text)
        del text
        if not (self.key and self.secret and self.url):
            sys.exit("자격 증명 또는 api_url을 찾지 못함 (값은 출력하지 않음)")

    def redact(self, s):
        s = str(s)
        for v in (self.key, self.secret):
            s = s.replace(v, "<REDACTED>").replace(urllib.parse.quote(v, safe=""), "<REDACTED>")
        return re.sub(r"(?i)([?&](apikey|signature)=)[^&\"' ]+", r"\1<REDACTED>", s)

    def call(self, command, **params):
        params = {k: v for k, v in params.items() if v is not None}
        params.update(command=command, response="json", apikey=self.key)
        q = "&".join(f"{k}={urllib.parse.quote(str(v), safe='')}" for k, v in sorted(params.items(), key=lambda kv: kv[0].lower()))
        sig = base64.b64encode(hmac.new(self.secret.encode(), q.lower().encode(), hashlib.sha1).digest()).decode()
        url = f"{self.url}?{q}&signature={urllib.parse.quote(sig, safe='')}"
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                body = json.load(r)
        except urllib.error.HTTPError as e:
            raw = e.read()
            body = json.loads(raw) if raw else {"_http_error": e.code}
        except Exception as e:  # 네트워크 오류 (VPN 미연결 등)
            return {"_error": self.redact(f"{type(e).__name__}: {e}")}
        return next(iter(body.values())) if isinstance(body, dict) and len(body) == 1 else body

    def wait_job(self, jobid, timeout_s=120):
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            r = self.call("queryAsyncJobResult", jobid=jobid)
            if r.get("jobstatus") in (1, 2):
                return r
            time.sleep(2)
        return {"_error": f"async job {jobid} timeout"}


def out(cs, obj, save=None):
    text = cs.redact(json.dumps(obj, ensure_ascii=False, indent=1))
    print(text)
    if save:
        with open(save, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def find_rule(cs, name):
    r = cs.call("listLoadBalancerRules", listall="true")
    rules = r.get("loadbalancerrule", []) if isinstance(r, dict) else []
    if name:
        rules = [x for x in rules if x.get("name") == name]
    return r, rules


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tfvars")
    ap.add_argument("action", choices=["spec", "list", "create", "delete"])
    ap.add_argument("--rule")
    ap.add_argument("--pingpath")
    ap.add_argument("--interval", type=int)
    ap.add_argument("--timeout", type=int)
    ap.add_argument("--unhealthy", type=int)
    ap.add_argument("--healthy", type=int)
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--save")
    a = ap.parse_args()
    cs = CS(a.tfvars)

    if a.action == "spec":
        r = cs.call("listApis", name="createLBHealthCheckPolicy")
        api = (r.get("api") or [{}])[0] if isinstance(r, dict) else {}
        out(cs, {"name": api.get("name"), "isasync": api.get("isasync"), "description": api.get("description"),
                 "params": sorted(({"name": p.get("name"), "required": p.get("required"), "type": p.get("type"),
                                    "description": p.get("description")} for p in api.get("params", [])), key=lambda p: p["name"])}
            if api else r, a.save)
        return

    raw, rules = find_rule(cs, a.rule)
    if a.action == "list":
        if not rules:
            out(cs, {"rules": [], "raw": raw if "errortext" in raw else None}, a.save)
            return
        res = []
        for x in rules:
            p = cs.call("listLBHealthCheckPolicies", lbruleid=x["id"])
            res.append({"rule": x.get("name"), "rule_id": x["id"], "algorithm": x.get("algorithm"), "state": x.get("state"),
                        "healthcheckpolicies": p.get("healthcheckpolicies", p) if isinstance(p, dict) else p})
        out(cs, res, a.save)
        return

    if len(rules) != 1:
        sys.exit(f"--rule 이름으로 LB 규칙을 정확히 1개 찾지 못함 (찾은 수: {len(rules)})")
    rule = rules[0]

    if a.action == "create":
        params = {"lbruleid": rule["id"], "pingpath": a.pingpath, "intervaltime": a.interval,
                  "responsetimeout": a.timeout, "unhealthythreshold": a.unhealthy, "healthythreshold": a.healthy,
                  "description": "stage1 spike C-2 test"}
        print("요청: createLBHealthCheckPolicy", json.dumps({"rule": rule.get("name"), **params}, ensure_ascii=False))
        if not a.yes:
            print("dry-run: --yes 없이 실행하지 않음")
            return
        r = cs.call("createLBHealthCheckPolicy", **params)
        out(cs, {"step": "create.response", "response": r}, a.save)
        if isinstance(r, dict) and r.get("jobid"):
            out(cs, {"step": "create.job", "job": cs.wait_job(r["jobid"])}, a.save)
        return

    if a.action == "delete":
        p = cs.call("listLBHealthCheckPolicies", lbruleid=rule["id"])
        ids = [hp.get("id") for grp in (p.get("healthcheckpolicies") or []) for hp in (grp.get("healthcheckpolicy") or [])]
        print("요청: deleteLBHealthCheckPolicy", json.dumps({"rule": rule.get("name"), "policy_ids": ids}, ensure_ascii=False))
        if not a.yes:
            print("dry-run: --yes 없이 실행하지 않음")
            return
        for pid in ids:
            r = cs.call("deleteLBHealthCheckPolicy", id=pid)
            out(cs, {"step": "delete.response", "id": pid, "response": r}, a.save)
            if isinstance(r, dict) and r.get("jobid"):
                out(cs, {"step": "delete.job", "id": pid, "job": cs.wait_job(r["jobid"])}, a.save)


if __name__ == "__main__":
    main()
