"""Game-wide x64 observations. No mod profiles or address lists."""
from collections import Counter, defaultdict
import hashlib
import re
import struct

from iced_x86 import Decoder, FlowControl, OpKind, Register, Mnemonic, RegisterExt
from game_image import pe_image
import instruction_alignment as alignment
from watch_evidence import Convention


def sha(data):
    return hashlib.sha256(data).hexdigest()


def symbols(span, raw, opt):
    def integer(at, fmt="I"):
        return struct.unpack("<"+fmt, span(at, struct.calcsize("<"+fmt)))[0]

    def name(at):
        buf = bytearray()
        for i in range(1024):
            byte = span(at+i, 1)[0]
            if not byte:
                return buf.decode("ascii", "replace")
            buf.append(byte)
        raise ValueError("Unterminated PE name")

    result = {}
    exports, _, imports, _ = struct.unpack_from("<4I", raw, opt+112)
    if imports:
        for i in range(4096):
            thunk, _, _, dll, address = struct.unpack("<5I", span(imports+20*i, 20))
            if not dll:
                break
            module = name(dll)
            for j in range(65536):
                word = integer((thunk or address)+8*j, "Q")
                if not word:
                    break
                label = "#"+str(word & 65535) if word >> 63 else name(word+2)
                result["import "+module+"!"+label] = hex(address+8*j)
    if exports:
        n, table, names, ordinals = struct.unpack("<4I", span(exports+24, 16))
        for i in range(min(n, 65536)):
            slot = integer(ordinals+2*i, "H")
            result["export "+name(integer(names+4*i))] = hex(integer(table+4*slot))
    return result


def field(ins, decoder):
    """Record encoded displacement or immediate, labeling stack and possible frame references separately."""
    off = decoder.get_constant_offsets(ins)
    if (ins.memory_base != Register.NONE
            and not ins.is_ip_rel_memory_operand and off.displacement_size
            and any(ins.op_kind(k)==OpKind.MEMORY for k in range(ins.op_count))):
        kind = "stack" if ins.memory_base==Register.RSP else "base-pointer" if ins.memory_base==Register.RBP else "displacement"
        return kind, off.displacement_offset, off.displacement_size, ins.memory_displacement
    if off.immediate_size and ins.flow_control == FlowControl.NEXT and ins.op_count:
        if ins.op_kind(ins.op_count-1) in (OpKind.IMMEDIATE8, OpKind.IMMEDIATE32,
                                            OpKind.IMMEDIATE8TO64, OpKind.IMMEDIATE32TO64):
            return "immediate", off.immediate_offset, off.immediate_size, ins.immediate(ins.op_count-1)


def inspect(exe):
    span, directory, size, _, raw, sections = pe_image(exe)
    nt = struct.unpack_from("<I", raw, 60)[0]
    opt = nt+24
    table = opt+struct.unpack_from("<H", raw, nt+20)[0]
    info, texts, strings = {}, {}, defaultdict(list)
    for i, (start, end, pos) in enumerate(sections):
        label = raw[table+40*i:table+40*i+8].rstrip(b"\0").decode("ascii", "replace")
        flags = struct.unpack_from("<I", raw, table+40*i+36)[0]
        data = raw[pos:pos+end-start]
        info[label] = dict(start=hex(start), size=len(data), flags=hex(flags), sha256=sha(data))
        if flags & 0x20000000:
            continue
        for pat, enc in ((rb"[\x20-\x7e]{5,512}\0","ascii"), (rb"(?:[\x20-\x7e]\0){5,512}\0\0","utf-16le")):
            for hit in re.finditer(pat, data):
                text = hit[0].decode(enc)[:-1]
                if re.search("[a-zA-Z]{3}",text):
                    addr = start+hit.start()
                    texts[addr] = text
                    strings[text].append(hex(addr))
    warnings = []
    try:
        api = symbols(span, raw, opt)
    except (ValueError, struct.error) as exc:
        warnings.append("PE import/export tables: "+str(exc))
        api = {}
    api_at = {int(at,16):name for name,at in api.items()}
    funcs = {}
    if size % 12:
        raise ValueError("Invalid x64 unwind table")
    for start, end, _ in struct.iter_unpack("<III", span(directory,size)):
        if end <= start:
            raise ValueError("Invalid x64 unwind range")
        body = bytes(span(start,end-start))
        codes, calls, refs, constants = [], set(), set(), []
        lengths = bytearray()
        labels = {}
        definitions = {}
        owners = bytearray()
        convention = Convention()
        array_ops = []
        decoder = Decoder(64,body,ip=start)
        for ins in decoder:
            if len(codes)<48 and not convention.done:
                convention.observe(ins)
            if ins.memory_index!=Register.NONE and ins.memory_base!=Register.RSP:
                array_ops.append((len(codes),"index scale",ins.memory_index_scale))
            if ins.mnemonic in (Mnemonic.IMUL,Mnemonic.SHL,Mnemonic.SHR,Mnemonic.SAR) and ins.op_count>=2:
                imm = decoder.get_constant_offsets(ins)
                if imm.immediate_size:
                    factor=ins.immediate(ins.op_count-1)
                    if 0<factor<=65536:
                        op={Mnemonic.IMUL:"multiply",Mnemonic.SHL:"shift left"}.get(ins.mnemonic,"shift right")
                        array_ops.append((len(codes),op,factor))
            if ins.is_call_near or ins.is_jmp_short_or_near and not start <= ins.near_branch_target < end:
                calls.add(hex(ins.near_branch_target))
            if ins.is_ip_rel_memory_operand:
                addr = ins.ip_rel_memory_address
                label = texts.get(addr) or api_at.get(addr)
                if label:
                    refs.add(label)
                    labels[len(codes)] = label
            # Approximate one-hop ownership within six decoded instructions.
            # Keep these hints separate from directly encoded displacements.
            pos = len(codes)
            source = definitions.get(ins.memory_base)
            if (source is not None and pos-source<=6 and ins.memory_index==Register.NONE
                    and ins.op_count>=2 and ins.mnemonic in (Mnemonic.MOV,Mnemonic.LEA,Mnemonic.CMP)
                    and ins.memory_displacement<0x10000):
                owners.extend(struct.pack("<IIB",pos,source,int(ins.memory_displacement==0)))
            if ins.flow_control!=FlowControl.NEXT:
                definitions.clear()
            elif ins.op_count and ins.op0_kind==OpKind.REGISTER:
                dest = ins.op0_register
                definitions.pop(RegisterExt.full_register(dest),None)
                if (ins.mnemonic==Mnemonic.MOV and ins.op1_kind==OpKind.MEMORY
                        and Register.RAX<=dest<=Register.R15
                        and ins.memory_base not in (Register.NONE,Register.RSP,Register.RIP)
                        and ins.memory_index==Register.NONE and 0<ins.memory_displacement<=0x200000):
                    definitions[dest]=pos
            # Restrict layout evidence to explicit encoded fields. The seven
            # instruction context stays comparable when the literal changes.
            if ins.memory_displ_size or ins.op_count >= 2:
                part = field(ins,decoder)
                if part and 0 <= part[3] <= 0x200000:
                    constants.append((len(codes),ins.ip+part[1],part[0][0],part[2],part[3]))
            # Low nibble is the instruction width. Addressing form in the
            # high nibble distinguishes an indexed access from a plain load.
            form = (2 if ins.memory_index!=Register.NONE else
                    1 if ins.memory_base==Register.RSP else 0)
            lengths.append(ins.len | (form<<4))
            codes.append(ins.code)
        ops = struct.pack("<%dH"%len(codes), *codes)
        witnesses = bytearray()
        for n,at,kind,width,value in constants:
            # Clamp to the function edge without losing the operand's
            # position within its window. Short functions get no such lead.
            left = min(max(0,n-3),max(0,len(codes)-7))
            context = bytes([n-left])+ops[left*2:left*2+14]
            if len(context)==15 or len(codes)<7:
                witnesses.extend(struct.pack("<8sIcBI", hashlib.sha256(context).digest()[:8], at, kind.encode(), width, value))
        funcs[hex(start)] = dict(size=end-start,sha256=sha(body),shape=sha(ops),
                                 abi=convention.result(),array_ops=array_ops,
                                 instructions=(ops+lengths).hex(),labels=labels,owners=owners.hex(),prefix=codes[:120],calls=sorted(calls),refs=sorted(refs),fields=witnesses.hex())
    return dict(sections=info, symbols=api, strings=strings, functions=funcs, warnings=warnings)


def shingles(row):
    ops = row["prefix"]
    return {tuple(ops[i:i+6]) for i in range(len(ops)-5)}


def unique_keys(rows, key):
    freq = Counter(v[key] for v in rows.values())
    return {v[key]:k for k,v in rows.items() if freq[v[key]]==1}


def caller_consensus(old,new,pairs):
    """Compare both directions of the matched caller graph, including changed prologues."""
    paired={a:r["target"] for a,r in pairs.items() if r.get("target") and not r.get("shared")}
    taken=set(paired.values())
    left,right=defaultdict(set),defaultdict(set)
    for caller,target in paired.items():
        for child in old[caller]["calls"]:
            if child in old and child not in pairs:
                left[child].add(target)
        for child in new[target]["calls"]:
            if child in new and child not in taken:
                right[child].add(target)
    proposals={}
    for a,callers in left.items():
        if len(callers)<8:
            continue
        options=Counter(dest for caller in callers for dest in set(new[caller]["calls"]) if dest in right)
        compatible=[(b,n) for b,n in options.items() if n>=8 and n>=.8*max(len(callers),len(right[b]))
                    and max(old[a]["size"],new[b]["size"])<=3*min(old[a]["size"],new[b]["size"])]
        if len(compatible)==1:
            b,n=compatible[0]
            proposals[a]=dict(target=b,method="reciprocal caller lead",shared_callers=n,
                              previous_caller_count=len(callers),current_caller_count=len(right[b]))
    counts=Counter(v["target"] for v in proposals.values())
    pairs.update({a:v for a,v in proposals.items() if counts[v["target"]]==1})


def relocate(before, after):
    """Only unique exact bodies are exact. Rank uncertain changes separately."""
    old, new = before["functions"], after["functions"]
    pairs, used = {}, set()
    for key, method in (("sha256","identical bytes"),("shape","opcode sequence")):
        left, right = unique_keys(old,key), unique_keys(new,key)
        for val, a in left.items():
            b = right.get(val)
            if not b or b in used or a in pairs:
                continue
            if key=="shape" and len(old[a]["prefix"]) < 8:
                continue
            pairs[a] = dict(target=b, method=method)
            used.add(b)
    # Vote with rare opcode windows and referenced labels. Ties and collisions
    # remain unresolved. Scores describe shared evidence, not probabilities.
    def features(v):
        return shingles(v) | set(v["refs"])
    idx = defaultdict(list)
    for b,row in new.items():
        if b not in used:
            for f in features(row):
                if len(idx[f]) <= 64:
                    idx[f].append(b)
    leads = {}
    for a,row in old.items():
        if a in pairs:
            continue
        weights = Counter()
        total = 0
        for f in sorted(features(row), key=str):
            hits = idx.get(f,())
            if 0 < len(hits) <= 64:
                weight = (6 if isinstance(f,str) else 1) / len(hits)**0.5
                total += weight
                for b in hits:
                    weights[b] += weight
        best = weights.most_common(3)
        if best:
            b,score = best[0]
            leads[a] = dict(ranked=[[k,round(v,2)] for k,v in best], total=round(total,2))
            if score >= 5 and score >= .6*total and (len(best)==1 or score > best[1][1]*1.7):
                leads[a]["candidate"] = b
    counts = Counter(v.get("candidate") for v in leads.values())
    for a,lead in leads.items():
        b = lead.pop("candidate", None)
        if b and counts[b]==1:
            pairs[a] = dict(target=b,method="context lead",**lead)
    # An extra vote requires two independently paired callers and some
    # local opcode evidence. Never reuse an already claimed destination.
    used.update(pair["target"] for pair in pairs.values())
    votes = defaultdict(Counter)
    for caller,pair in pairs.items():
        targets = set(new[pair["target"]]["calls"]) - used
        for site in old[caller]["calls"]:
            if site in pairs or site not in leads:
                continue
            for at,score in leads[site]["ranked"]:
                if at in targets and score>=2:
                    votes[site][at] += 1
    winners = {k:v.most_common(1)[0] for k,v in votes.items()}
    counts = Counter(at for at,n in winners.values() if n>=2)
    for a,(b,n) in winners.items():
        if counts[b]==1 and n>=2 and n>sum(votes[a].values())-n:
            pairs[a] = dict(target=b,method="caller lead",shared_callers=n,**leads[a])
    alignment.refine(old,new,pairs)
    caller_consensus(old,new,pairs)
    result, fields = [], []
    for a,v in old.items():
        match = pairs.get(a,dict(method="unresolved",**leads.get(a,{})))
        b = match.get("target")
        row = dict(previous=a, old_size=v["size"], **match)
        if b:
            w = new[b]
            row.update(size=w["size"],moved=a!=b,
                       refs_added=sorted(set(w["refs"])-set(v["refs"])),
                       refs_removed=sorted(set(v["refs"])-set(w["refs"])))
            if v["sha256"] != w["sha256"]:
                fields.extend(field_changes(a,b,v,w,match["method"]))
        result.append(row)
    return result,fields


def field_changes(a,b,v,w,method):
    def index(row):
        groups = defaultdict(list)
        samples = list(operands(row))
        for n,(ctx,at,kind,width,value) in enumerate(samples):
            groups[ctx,kind,width].append((at,value,n))
        indexed = {}
        for k,entries in groups.items():
            if len(entries)==1:
                indexed[k] = entries[0][:2]
                continue
            # Distinguish repeated array accesses only when the adjacent
            # operand contexts on both sides make a unique sequence.
            neighbors = defaultdict(list)
            for at,value,n in entries:
                if 0<n<len(samples)-1:
                    neighbors[k+(samples[n-1][0],samples[n+1][0])].append((at,value))
            for context,hits in neighbors.items():
                if len(hits)==1:
                    indexed[context] = hits[0]
        return indexed
    claimed = {}
    left,right = index(v),index(w)
    for key,(prev,x) in left.items():
        if key in right:
            at,y = right[key]
            if x!=y:
                claimed[prev] = dict(previous_function=a,function=b,previous_operand=prev,operand=at,
                           kind=alignment.KINDS[key[1]],width=key[2],
                           old=hex(x),new=hex(y),context=key[0],neighbors=key[3:],method=method)
    yield from claimed.values()
    if "instructions" in v and "instructions" in w:
        for row in alignment.align_fields(a,b,v,w,operands,claimed):
            yield dict(row,method=method)



def operands(row):
    for ctx,at,kind,width,value in struct.iter_unpack("<8sIcBI", bytes.fromhex(row["fields"])):
        yield ctx.hex(),hex(at),kind.decode(),width,value
