"""Explanations and conservative layout observations for user-selected addresses."""
from bisect import bisect_right
from collections import defaultdict
from functools import lru_cache
import struct

from iced_x86 import FlowControl, InstructionInfoFactory, Mnemonic, OpAccess, Register, RegisterExt
import instruction_alignment as alignment

ARGS={Register.RCX:"rcx",Register.RDX:"rdx",Register.R8:"r8",Register.R9:"r9",
      **{getattr(Register,"ZMM"+str(i)):"xmm"+str(i) for i in range(4)}}
READS={OpAccess.READ,OpAccess.COND_READ,OpAccess.READ_WRITE,OpAccess.READ_COND_WRITE}
WRITES={OpAccess.WRITE,OpAccess.READ_WRITE}


class Convention:
    """Windows x64 entry observations, limited to the first straight-line block."""
    def __init__(self):
        self.factory=InstructionInfoFactory()
        self.live=set()
        self.written=set()
        self.done=False
        self.stack=set()

    def observe(self,ins):
        if self.done:
            return
        for access in self.factory.info(ins).used_registers():
            reg=RegisterExt.full_register(access.register)
            if reg in ARGS and reg not in self.written and access.access in READS:
                self.live.add(ARGS[reg])
            if access.access in WRITES:
                self.written.add(reg)
        if (ins.memory_base==Register.RSP and Register.RSP not in self.written
                and 40<=ins.memory_displacement<256):
            self.stack.add(ins.memory_displacement)
        self.done=ins.flow_control!=FlowControl.NEXT

    def result(self):
        return dict(entry_reads=sorted(self.live),stack_slots=sorted(self.stack))


def describe(previous,current,changes,requests):
    from executable_map import operands
    pairs={int(r["previous"],16):r for r in changes["functions"]}
    starts=sorted(pairs)
    old,new=previous["functions"],current["functions"]
    incoming=defaultdict(list)
    for addr,f in old.items():
        for to in f["calls"]:
            incoming[to].append(addr)

    @lru_cache(8)
    def paired_indices(a,b):
        left=layout("old",a)[0]
        right=layout("new",b)[0]
        return alignment.align(left,right)

    def additional_site(row,a,b,point):
        # Tiny accessors lack the old seven-instruction signature. A byte-identical
        # body and a known operand boundary in the new image still establish a site.
        at=point-int(a,16)+int(b,16)
        if old[a]["sha256"]==new[b]["sha256"]:
            for _,site,k,width,val in operands(new[b]):
                if site==hex(at):
                    row.update(status="unchanged operand lead",target=site,kind=alignment.KINDS[k],
                               width=width,old=hex(val),new=hex(val),method="identical encoded site")
            return
        # RBP is sometimes allocated as an ordinary base register. Keep this
        # separate from RSP and require strong order support and an unchanged width.
        if not old[a].get("instructions") or not new[b].get("instructions"):
            return
        _,li,left,_=layout("old",a)
        right=layout("new",b)[2]
        i=bisect_right(li,point-int(a,16))-1
        if i not in left or left[i][0]!=hex(point):
            return
        aligned=paired_indices(a,b)
        if i not in aligned:
            return
        j,reason=aligned[i]
        if j not in right or {left[i][1],right[j][1]}!={"b","d"} or left[i][2]!=right[j][2]:
            return
        support=sum(aligned.get(t,(None,))[0]==j+t-i for t in range(i-8,i+9))
        if support<8:
            return
        site,k,width,value=right[j]
        if row.get("new") and row["new"]!=hex(value):
            row["reason"]="Repeated value and aligned site disagree"
            return
        row.update(status="operand lead" if value!=left[i][3] else "unchanged operand lead",
                   target=site,kind=alignment.KINDS[k],width=width,old=hex(left[i][3]),new=hex(value),
                   method="changed base register",alignment=reason,support=support)
        row.pop("reason",None)

    @lru_cache(12)
    def layout(side,addr):
        record=(old if side=="old" else new)[addr]
        codes,offsets=alignment.decode(record)
        fields=alignment.entries(record,int(addr,16),offsets,operands)
        owners={i:(src,zero) for i,src,zero in struct.iter_unpack("<IIB",bytes.fromhex(record.get("owners","")))}
        return codes,offsets,fields,owners

    def location(side,addr,point):
        record=(old if side=="old" else new)[addr]
        if not record.get("instructions"):
            return {}
        codes,offsets,fields,owners=layout(side,addr)
        i=bisect_right(offsets,point-int(addr,16))-1
        if not 0<=i<len(codes):
            return {}
        result=dict(instruction=hex(int(addr,16)+offsets[i]))
        if i in fields and fields[i][0]==hex(point):
            at,k,width,value=fields[i]
            result.update(encoded=hex(value),width=width,kind=alignment.KINDS[k])
        if i in owners:
            src,zero=owners[i]
            if src in fields:
                result.update(owner_site=fields[src][0],owner_offset=hex(fields[src][3]),zero_member=bool(zero))
        near=[item for item in record.get("array_ops",[]) if abs(i-item[0])<=12]
        result["nearby_array_evidence"]=near
        result["stride_candidates"]=sorted({n if op in ("multiply","index scale") else 1<<n
                                           for _,op,n in near if op in ("multiply","index scale") or n<17})
        if any(op=="shift right" for _,op,n in near):
            result["count_hint"]="Nearby division by a power of two. Check byte span versus element count."
        return result

    for row in alignment.watch(previous,current,changes,requests):
        point=int(row["previous"],16)
        i=bisect_right(starts,point)-1
        start=starts[i] if i>=0 else None
        parent=pairs.get(start)
        if not parent or point>=start+old[hex(start)]["size"]:
            row.update(reason="Outside recorded unwind ranges",check="Confirm the previous build and address type.")
            yield row
            continue
        a=hex(start)
        b=parent.get("target")
        row.update(previous_function=a,parent_method=parent.get("method"),previous_callers=incoming[a][:8])
        if b:
            row["function"]=b
        if point==start:
            if b:
                before,after=old[a].get("abi"),new[b].get("abi")
                row.update(previous_abi=before,current_abi=after,abi_evidence="unavailable" if not before or not after
                           else "entry inputs changed" if before!=after else "same observed inputs")
            row["check"]="Verify caller arguments, return type and stack layout. Entry reads cannot prove a prototype."
        else:
            if b and row["status"] in ("unresolved","value only"):
                additional_site(row,a,b,point)
            before=location("old",a,point)
            row["previous_access"]=before
            if b and row.get("target"):
                after=location("new",b,int(row["target"],16))
                row["current_access"]=after
                row["layout_changes"]=[k for k in ("kind","width","owner_offset","zero_member")
                                       if before.get(k)!=after.get(k)]
            row["check"]="Confirm owner, width, units and reachability. For arrays compare stride, count versus end pointer and capacity at multiple indices."
        if row["status"]=="unresolved":
            if not b:
                row.setdefault("reason","Containing routine has no unique match" if point!=start else
                               "Candidates lack independent support" if row.get("ranked") else "No supported candidate")
                row["check"]="Review callers and labels first. Keep the dependent operation disabled."
                if parent.get("ranked"):
                    row["parent_candidates"]=parent["ranked"]
            elif "instructions" not in old[a] or "instructions" not in new[b]:
                row["reason"]="No instruction positions in this snapshot"
                row["check"]="Rescan both full games."
            elif "encoded" in row.get("previous_access",{}):
                row.setdefault("reason","Paired routine but no unique, supported operand alignment")
            else:
                row.setdefault("reason","Unsupported operand or insufficient instruction boundary evidence")
        if row["status"] in ("possible inlining","value only","interior lead"):
            row["check"]="Do not use this as a callable entry. Confirm its enclosing routine and independent consumers."
        yield row
