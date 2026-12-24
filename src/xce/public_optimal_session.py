"""Local session manager for reviewed six-flow routes in the public launcher."""
import copy
import re
import secrets
import threading
from . import optimal_flow

class Session:
    ACTIONS=frozenset(("optimal-catalog","optimal-plan","optimal-verify","optimal-execute","optimal-status"))

    def __init__(self):
        self.lock=threading.Lock()
        self.plans={}
        self.jobs={}

    def busy(self):
        with self.lock:return any(item["state"]=="running" for item in self.jobs.values())

    def _packet(self,key,record):
        if type(record) is not dict or not re.fullmatch("[a-f0-9]{64}",str(record.get("plan_hash",""))):
            raise ValueError("Invalid planner receipt")
        return {"plan_id":key,"plan":copy.deepcopy(record)}

    def _plan(self,q):
        key=q.get("plan_id")
        if not isinstance(key,str):raise ValueError("Select a plan from this session")
        with self.lock:record=copy.deepcopy(self.plans.get(key))
        if record is None:raise ValueError("Plan expired; plan again")
        return key,record

    def action(self,action,q,*,legacy_busy=False):
        if action not in self.ACTIONS or type(q) is not dict:raise ValueError("Invalid request")
        if action=="optimal-catalog":
            if q:raise ValueError("Unexpected catalog fields")
            return optimal_flow.catalog()
        if action=="optimal-plan":
            if set(q)!={"goal","request"} or type(q["request"]) is not dict or not isinstance(q["goal"],str):
                raise ValueError("Choose exactly one workflow and valid request fields")
            record=optimal_flow.plan(q["goal"],request=q["request"])
            key=secrets.token_hex(16);packet=self._packet(key,record)
            with self.lock:
                while len(self.plans)>=32:self.plans.pop(next(iter(self.plans)))
                self.plans[key]=copy.deepcopy(record)
            return packet
        if action=="optimal-status":
            if set(q)!={"job_id"} or not isinstance(q["job_id"],str):raise ValueError("Invalid job")
            with self.lock:result=copy.deepcopy(self.jobs.get(q["job_id"]))
            if result is None:raise ValueError("Unknown job")
            return result
        if action=="optimal-verify":
            if set(q)!={"plan_id"}:raise ValueError("Unknown plan fields")
            key,record=self._plan(q)
            return self._packet(key,optimal_flow.verify(record))
        if set(q)!={"plan_id","approve","confirm"} or q.get("confirm") is not True:
            raise ValueError("Explicit approval of this exact plan required")
        key,record=self._plan(q)
        if q.get("approve")!=record["plan_hash"]:raise ValueError("Wrong plan approval hash")
        fresh=optimal_flow.verify(record)
        if fresh["plan_hash"]!=record["plan_hash"] or fresh["status"]!="READY" or fresh.get("blocked"):
            raise ValueError("Plan has unresolved gates")
        with self.lock:
            if legacy_busy or any(item["state"]=="running" for item in self.jobs.values()):
                raise ValueError("Wait for the current build")
            while len(self.jobs)>=32:self.jobs.pop(next(iter(self.jobs)))
            job_id="optimal-"+secrets.token_hex(16)
            self.jobs[job_id]={"state":"running"}
        def worker():
            try:
                result=optimal_flow.execute(fresh,consent_token=q["approve"])
                status=str(result.get("status","")).upper()
                value={"state":"failed" if status in ("BLOCKED","FAILED","ERROR","DENIED") else "complete","result":result}
            except Exception as exc:value={"state":"failed","error":str(exc)[:1800]}
            with self.lock:self.jobs[job_id]=value
        threading.Thread(target=worker,daemon=True).start()
        return {"job_id":job_id}
