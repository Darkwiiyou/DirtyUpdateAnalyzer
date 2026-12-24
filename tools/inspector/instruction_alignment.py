"""Align decoded instructions by order and local context, independent of build IDs."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import accumulate
import struct

from iced_x86 import Instruction


@lru_cache(None)
def mnemonic(code):
    return Instruction.create(code).mnemonic


def decode(row):
    """Lengths allow address translation even when instruction widths change."""
    raw = bytes.fromhex(row["instructions"])
    count = len(raw)//3
    tags = raw[2*count:]
    lengths = [code & 15 for code in tags]
    if len(raw)!=3*count or sum(lengths)!=row["size"] or 0 in lengths:
        raise ValueError("Invalid instruction stream in snapshot")
    codes = struct.unpack_from(f"<{count}H",raw)
    tokens = [op | ((tags[i]>>4)<<16) for i,op in enumerate(codes)]
    for i,label in row.get("labels",{}).items():
        tokens[int(i)] = (tokens[int(i)],label)
    return tuple(tokens), list(accumulate(lengths,initial=0))


def windows(values,n):
    return (values[i:i+n] for i in range(len(values)-n+1))


def anchors(left,right,n=8):
    """Longest ordered chain of unique shared windows, in O(N log N)."""
    def unique(seq):
        seen = {}
        for i,key in enumerate(windows(seq,n)):
            seen[key] = None if key in seen else i
        return seen
    old,new = unique(left),unique(right)
    ends,tails,links = [],[],[]
    for key,i in old.items():
        j = new.get(key)
        if i is None or j is None:
            continue
        k = bisect_left(ends,j)
        links.append((i,j,tails[k-1] if k else None))
        if k==len(ends):
            ends.append(j)
            tails.append(len(links)-1)
        else:
            ends[k],tails[k] = j,len(links)-1
    result = []
    prev = tails[-1] if tails else None
    while prev is not None:
        i,j,prev = links[prev]
        result.append((i,j))
    return reversed(result)


def align(left,right):
    """Only align within bounded gaps. Never force an equal relative byte offset."""
    if left==right:
        return {i:(i,"same opcode order") for i in range(len(left))}
    matches = {}
    def gap(a,b,end,stop):
        if end<=a or stop<=b:
            return
        if left[a:end]==right[b:stop]:
            for n in range(end-a):
                matches[a+n] = (b+n,"between anchors")
            return
        if (end-a)*(stop-b)>65536 or max(end-a,stop-b)>512:
            return
        x,y = left[a:end],right[b:stop]
        # Matching in both directions rejects many accidental runs in repeats.
        forward = SequenceMatcher(None,x,y,autojunk=False).get_matching_blocks()
        reverse = SequenceMatcher(None,y,x,autojunk=False).get_matching_blocks()
        back = {i+d:j+d for j,i,size in reverse for d in range(size)}
        for i,j,size in forward:
            if size < 3 and (i!=j or i>1) and (len(x)-i!=len(y)-j or len(x)-i>2):
                continue
            for d in range(size):
                if back.get(i+d)==j+d:
                    matches[a+i+d] = (b+j+d,"ordered run")
    a=b=0
    for i,j in anchors(left,right):
        if i<a or j<b:
            continue
        gap(a,b,i,j)
        a,b=i,j
        while a<len(left) and b<len(right) and left[a]==right[b]:
            matches[a]=(b,"unique window")
            a+=1
            b+=1
    gap(a,b,len(left),len(right))
    return matches


def entries(row,start,offsets,operands):
    out = {}
    for ctx,addr,kind,width,value in operands(row):
        rel = int(addr,16)-start
        i = bisect_right(offsets,rel)-1
        if 0<=i<len(offsets)-1 and rel+width<=offsets[i+1]:
            out[i] = (addr,kind,width,value)
    return out


def align_fields(a,b,v,w,operands,claimed):
    """Recover gaps between established instructions, including narrow/wide fields."""
    left,li = decode(v)
    right,ri = decode(w)
    old = entries(v,int(a,16),li,operands)
    new = entries(w,int(b,16),ri,operands)
    def sources(row):
        return {i:(src,zero) for i,src,zero in struct.iter_unpack("<IIB",bytes.fromhex(row.get("owners","")))}
    previous_sources,current_sources = sources(v),sources(w)
    matched = align(left,right)
    # Reordered arithmetic often retains a unique pair of field accesses
    # and their relative spacing even when the surrounding calls moved.
    def paired(seq,items):
        groups = defaultdict(list)
        for i,(_,kind,_,value) in items.items():
            if i+1 in items and kind=="d" and items[i+1][1]=="d":
                stride = items[i+1][3]-value
                if stride and abs(stride)<=4096:
                    groups[seq[i],seq[i+1],stride].append(i)
        return {key:lst[0] for key,lst in groups.items() if len(lst)==1}
    before,after = paired(left,old),paired(right,new)
    taken = {j for j,_ in matched.values()}
    for key,i in before.items():
        j = after.get(key)
        if j is None or i in matched or i+1 in matched or j in taken or j+1 in taken:
            continue
        if not any(abs(matched[t][0]-j)<=18 for t in range(i-16,i+17) if t in matched):
            continue
        for n in (0,1):
            matched[i+n]=(j+n,"paired fields")
            taken.add(j+n)
    keys = sorted(matched)
    occupied = {row["operand"] for row in claimed.values()}
    for i,(prev,kind,width,x) in old.items():
        if prev in claimed:
            continue
        if i in matched:
            j,reason = matched[i]
        else:
            # A reordered access must have the only compatible operation
            # in a short region bounded on both sides by matching code.
            pos = bisect_left(keys,i)
            if pos==0 or pos==len(keys):
                continue
            lo,hi = keys[pos-1],keys[pos]
            low,high = matched[lo][0],matched[hi][0]
            if max(hi-lo,high-low)>16:
                continue
            def candidates(seq,items,begin,end,used):
                return [k for k in range(begin+1,end) if k in items and k not in used
                        and items[k][1]==kind and seq[k]==left[i]]
            choices = candidates(right,new,low,high,taken)
            if len(choices)!=1 or len(candidates(left,old,lo,hi,matched))!=1:
                continue
            j,reason = choices[0],"bounded unique access"
        extra = {}
        if i not in previous_sources and j in current_sources and kind=="d":
            src,zero = current_sources[j]
            if src in new and new[src][1]=="d":
                addr,_,_,value = new[src]
                if zero and j not in new:
                    # The new member has no displacement. The encoded offset
                    # is the owner pointer, not the value of the member.
                    extra.update(member="0x0",access=hex(int(b,16)+ri[j]))
                    at,k,size,y = new[src]
                elif j in new:
                    extra.update(possible_owner=hex(value),owner_operand=addr)
        if j in new:
            at,k,size,y = new[j]
        elif "member" not in extra:
            continue
        if kind!=k or at in occupied or x==y:
            continue
        # Relative entry points alone are weak evidence. Require a neighborhood
        # with substantial local support, including for short methods.
        support = sum(t in matched and abs(matched[t][0]-j)<=16 for t in range(i-12,i+13))
        if support<6 and reason!="paired fields":
            continue
        yield dict(previous_function=a,function=b,previous_operand=prev,operand=at,
                   kind="owner lead" if "member" in extra else KINDS[kind],previous_width=width,width=size,old=hex(x),new=hex(y),
                   alignment=reason,support=support,**extra)


KINDS = {"s":"stack displacement","b":"base-pointer displacement","d":"displacement","i":"immediate"}


def refine(old,new,pairs):
    """Add independent graph and shared-body observations after one-to-one matching."""
    reverse = defaultdict(set)
    incoming = defaultdict(list)
    shapes = defaultdict(list)
    for b,row in new.items():
        shapes[row["shape"]].append(b)
        for target in row["calls"]:
            reverse[target].add(b)
    for caller,row in old.items():
        for target in row["calls"]:
            incoming[target].append(caller)
    used = {pair["target"] for pair in pairs.values()}
    proposals = {}
    for a,row in old.items():
        if a in pairs or "instructions" not in row:
            continue
        # Multiple old instances of the same code can collapse to one body.
        # Require agreement on labels, enough instructions and a unique target.
        same = shapes[row["shape"]]
        if len(same)==1 and len(row["prefix"])>=24 and row["refs"] and row["refs"]==new[same[0]]["refs"]:
            proposals[a] = dict(target=same[0],method="shared opcode lead",shared=True)
            continue
        callees = {pairs[k]["target"] for k in row["calls"] if k in pairs}
        # Find wrappers with an uncommon callee and a matching mnemonic
        # prefix despite changes in prologue immediates or register allocation.
        peers = {peer for dest in callees if len(reverse[dest])<=12 for peer in reverse[dest]} - used
        prefix = [mnemonic(code) for code in row["prefix"][:12]]
        hits = []
        for peer in peers:
            other = new[peer]
            length = 0
            for x,y in zip(prefix,other["prefix"]):
                if x!=mnemonic(y):
                    break
                length+=1
            if (length>=7 and len(set(prefix[:length]))>=4 and
                    max(row["size"],other["size"])<=2*min(row["size"],other["size"])):
                hits.append(peer)
        if len(hits)==1:
            proposals[a] = dict(target=hits[0],method="callee and prefix lead")
            continue
        # A helper may disappear into its callers. Preserve all plausible
        # containing bodies, never mark a containing address as a direct match.
        if len(row["refs"])<3:
            continue
        sites = {pairs[k]["target"] for k in incoming[a] if k in pairs}
        choices = []
        for site in sites:
            other = new[site]
            if "instructions" not in other or not set(row["refs"]).issubset(other["refs"]):
                continue
            hits = len(set(windows(decode(row)[0],11)) & set(windows(decode(other)[0],11)))
            if hits>=2:
                choices.append(dict(container=site,shared_windows=hits))
        if choices:
            proposals[a] = dict(method="possible inlining",containers=sorted(choices,key=lambda x:(-x["shared_windows"],x["container"])))
    counts = Counter(p.get("target") for p in proposals.values())
    for a,pair in proposals.items():
        if pair.get("shared") or "containers" in pair or counts[pair["target"]]==1:
            pairs[a] = pair


def watch(previous,current,changes,requests):
    """Project user-selected old instruction addresses through paired bodies."""
    from executable_map import operands
    rows = {int(r["previous"],16):r for r in changes["functions"]}
    starts = sorted(rows)
    old,new = previous["functions"],current["functions"]
    fields = {r["previous_operand"]:r for r in changes["operands"]}
    # Recurrence across distinct bodies is a value lead only. Never claim
    # a concrete new instruction address from a repeated displacement.
    recurrent = defaultdict(lambda:defaultdict(set))
    for hit in changes["operands"]:
        if hit["kind"] in ("displacement","owner lead"):
            recurrent[hit["old"]][hit["new"],hit["kind"]].add(hit["function"])
    @lru_cache(8)
    def mapping(a,b):
        x,xi = decode(old[a])
        y,yi = decode(new[b])
        return xi,yi,align(x,y)
    @lru_cache(8)
    def field_map(a,row_side):
        row = (old if row_side=="previous" else new)[a]
        return entries(row,int(a,16),decode(row)[1],operands)

    @lru_cache(128)
    def occurrences(value):
        # Untyped values can recur in unrelated objects. Count distinct
        # functions on both sides, including those with no known pairing.
        marker = value.to_bytes(4,"little").hex()
        def count(image):
            return sum(any(k=="d" and val==value for _,_,k,_,val in operands(row))
                       for row in image.values() if marker in row["fields"])
        return count(old),count(new)

    for name,where in requests.items():
        addr = int(where,0) if isinstance(where,str) else where
        if type(addr)!=int or not 0<=addr<=0xffffffff:
            raise ValueError("Expected a nonnegative 32-bit relative address")
        point = hex(addr)
        result = dict(name=name,previous=point,status="unresolved")
        if point in fields:
            hit = fields[point]
            result.update(status="operand lead",target=hit["operand"],old=hit["old"],new=hit["new"],method=hit["method"])
        elif addr in rows:
            hit = rows[addr]
            result.update(hit)
            if "target" in hit:
                result["status"]="function lead"
            elif hit.get("containers"):
                result["status"]="possible inlining"
        else:
            i = bisect_right(starts,addr)-1
            if i>=0:
                a = hex(starts[i])
                b = rows[starts[i]].get("target")
                if b and "instructions" in old[a] and "instructions" in new[b]:
                    xi,yi,matched = mapping(a,b)
                    n = bisect_left(xi,addr-starts[i])
                    if n in matched and xi[n]==addr-starts[i]:
                        j,method = matched[n]
                        support = sum(matched.get(t,(None,))[0]==j+t-n for t in range(n-8,n+9))
                        if support>=8:
                            result.update(status="interior lead",target=hex(int(b,16)+yi[j]),
                                          method=method,previous_function=a,function=b,support=support)
        if point in fields:
            # Additional occurrences are inspection sites, not alternative
            # automatic matches. In particular, an owner can be loaded twice.
            same = [at for _,at,k,_,val in operands(new[hit["function"]])
                    if k=="d" and hex(val)==hit["new"] and at!=hit["operand"]]
            if same:
                result["other_operands_in_function"] = same[:8]
            # Nearby labels help review reordered config readers. They do
            # not themselves establish which object owns a field.
            for side,image,func,site in (("previous",old,hit["previous_function"],point),
                                         ("current",new,hit["function"],hit["operand"])):
                record = image[func]
                if record.get("labels"):
                    _,offsets = decode(record)
                    pos = bisect_right(offsets,int(site,16)-int(func,16))-1
                    labels = [dict(distance=int(i)-pos,text=text) for i,text in record["labels"].items()
                              if abs(int(i)-pos)<=6]
                    if labels:
                        result[side+"_labels"] = labels
            for key in ("owner_operand","possible_owner","member","access","kind","alignment","width","previous_width"):
                if key in hit:
                    result[key] = hit[key]
        elif result["status"]=="unresolved" and starts and addr>=starts[0]:
            start = starts[bisect_right(starts,addr)-1]
            a = hex(start)
            owner = old[a]
            b = rows[start].get("target")
            if b and "instructions" in owner and "instructions" in new[b]:
                xi,yi,matched = mapping(a,b)
                n = bisect_right(xi,addr-start)-1
                before = field_map(a,"previous").get(n)
                if before and before[0]==point and n in matched:
                    after = field_map(b,"current").get(matched[n][0])
                    if after and before[1:]==after[1:]:
                        result.update(status="unchanged operand lead",target=after[0],kind=KINDS[after[1]],
                                      width=after[2],old=hex(before[3]),new=hex(after[3]))
                        yield result
                        continue
            raw = next((n for _,at,k,_,n in operands(owner) if at==point and k=="d"),None)
            if raw is not None:
                groups = recurrent.get(hex(raw),{})
                choices = sorted(((len(bodies),val,k) for (val,k),bodies in groups.items()),reverse=True)
                if choices and choices[0][0]>=3 and choices[0][0]>=3*sum(n for n,_,_ in choices[1:]):
                    count,val,k = choices[0]
                    prior_count,remaining = occurrences(raw)
                    if remaining*4<=prior_count:
                        result.update(status="value only",old=hex(raw),new=val,kind=k,functions=count,
                                      prior_functions=prior_count,remaining_functions=remaining)
                    else:
                        result.update(reason="Original displacement still widespread",prior_functions=prior_count,
                                      remaining_functions=remaining)
        yield result

