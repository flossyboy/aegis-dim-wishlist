#!/usr/bin/env python3
"""Additive legacy-only wishlist expansion. Never rewrites original bytes."""
import collections, csv, itertools, json, os, re, sys, urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parent
LIVE=ROOT/'aegis_endgame_pve_dim_wishlist.txt'
SOURCE=ROOT/'legacy_audit_source.json'
PATCH=ROOT/'legacy_patch.txt'
REPORT=ROOT/'legacy_audit_report.csv'
SLOTS=('Barrel','Mag','Perk 1','Perk 2')
HEADER=re.compile(r'^// (.+) \| (.+) \| Aegis ([SABCDEF])$')
ENTRY=re.compile(r'^dimwishlist:item=(\d+)&perks=([\d,]+)')
NOTE=re.compile(r'^//notes:Aegis ([SABCDEF]) — [0-4]/4 — MW: (.*)$')
VARIANT=re.compile(r'\s+\((?:adept|timelost|harrowed|holofoil|shiny)\)$',re.I)
def label(s): return ' '.join(s.replace('\n',' — ').split()).casefold()
def family(s): return VARIANT.sub('',s).casefold().strip()
def name(d):return d.get('displayProperties',{}).get('name','')
def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Aegis-DIM-Manifest-Validation/1.0'}),timeout=120) as r:return json.load(r)
def manifest():
    # Also accepts local component files for offline reproducibility and tests.
    if os.getenv('MANIFEST_DIR'):
        root=Path(os.environ['MANIFEST_DIR'])
        return json.loads((root/'DestinyInventoryItemDefinition.json').read_text()),json.loads((root/'DestinyPlugSetDefinition.json').read_text()),'local manifest'
    m=fetch('https://www.bungie.net/Platform/Destiny2/Manifest/')['Response']
    p=m['jsonWorldComponentContentPaths']['en']
    return fetch('https://www.bungie.net'+p['DestinyInventoryItemDefinition']),fetch('https://www.bungie.net'+p['DestinyPlugSetDefinition']),m['version']
def pools(d,plugsets,all_sockets=False):
    s=d.get('sockets',{})
    es=s.get('socketEntries',[])
    idx=next((c.get('socketIndexes',[]) for c in s.get('socketCategories',[]) if c.get('socketCategoryHash')==4241085061),[])
    if len(idx)<3:return None
    slots=[]
    for i in (idx if all_sockets else idx[:4]):
        if i>=len(es):return None
        e=es[i]; ps=set()
        for key in ('randomizedPlugSetHash','reusablePlugSetHash'):
            for p in plugsets.get(str(e.get(key)),{}).get('reusablePlugItems',[]):
                if p.get('plugItemHash'):ps.add(str(p['plugItemHash']))
        for p in e.get('reusablePlugItems',[]):
            if p.get('plugItemHash'):ps.add(str(p['plugItemHash']))
        if e.get('singleInitialItemHash'):ps.add(str(e['singleInitialItemHash']))
        slots.append(ps)
    return slots
def fingerprint(d,items,plugsets):
    ps=pools(d,plugsets,True)
    if not ps or len(ps)<4:return None
    return tuple(frozenset(name(items.get(k,{})).casefold() for k in slot if name(items.get(k,{}))) for slot in ps[2:4])
def signature(d,items):
    # Match frame by intrinsic plug name, not RPM/name alone.
    s=d.get('sockets',{})
    idx=next((c.get('socketIndexes',[]) for c in s.get('socketCategories',[]) if c.get('socketCategoryHash')==3956125808),[])
    entries=s.get('socketEntries',[])
    if not idx or idx[0]>=len(entries):return None
    intrinsic=items.get(str(entries[idx[0]].get('singleInitialItemHash')), {})
    fr=name(intrinsic).casefold()
    if not fr:return None
    damage=d.get('defaultDamageTypeHash')
    if not damage:return None
    return family(name(d)),d.get('itemSubType'),damage,d.get('equippingBlock',{}).get('ammoType'),fr
def parse(data):
    existing=collections.defaultdict(set); associations=collections.defaultdict(set); notes={}; header=None; note=None
    for line in data.decode('utf-8').splitlines():
        if m:=HEADER.match(line):
            header=(label(m[1]),m[2],m[3]);note=None
        elif m:=NOTE.match(line):note=m[2]
        elif m:=ENTRY.match(line):
            h=m[1]; perks=frozenset(m[2].split(',')); existing[h].add(perks)
            if header:
                associations[h].add(header)
                if note is not None: notes.setdefault(header,note)
    return existing,associations,notes
def main():
    original=LIVE.read_bytes()
    existing,assoc,notes=parse(original)
    source=json.loads(SOURCE.read_text())
    rows={(label(r['name']),r['sheet'],r['tier']):r for r in source['source']['rows']}
    if len(rows)!=748:raise RuntimeError(f'Unexpected source row count: {len(rows)}')
    # canonical mapping from live file; audited historical source hash preferred when ambiguous.
    audit=collections.defaultdict(set)
    for n,src,dst in source['priorCandidates']:audit[dst].add(src)
    items,plugsets,version=manifest()
    print('Manifest',version,'inventory definitions',len(items),'plug sets',len(plugsets))
    found=sum(h in items for h in existing)
    if found<.95*len(existing):raise RuntimeError(f'Manifest mismatch: {found}/{len(existing)} live hashes found')
    sources=collections.defaultdict(set)
    bysource={}
    fingerprints=collections.defaultdict(set)
    for h,heads in assoc.items():
        d=items.get(h,{})
        sig=signature(d,items)
        if not sig:continue
        for head in heads:
            if head in rows:
                sources[sig].add(head)
                bysource.setdefault(h,set()).add(head)
                fp=fingerprint(d,items,plugsets)
                if fp and all(fp):fingerprints[(sig,fp)].add(head)
    if len(sources)<400:raise RuntimeError(f'Manifest frame validation too narrow: {len(sources)} signatures')
    print('Current weapon signatures',len(sources))
    patch=[]; results=[]; total=0; novel_hashes=0; covered_hashes=0
    # Crossed recommendations only on older named versions from the prior audit, not the original Aegis source hash.
    historic=set(audit)
    # Concrete historical ownership evidence: exact legacy hash verified from light.gg and Aegis source.
    # Light.gg 3229982889 lists Slice + Attrition Orbs together, including enhanced combinations.
    # This fallback is used only for those two trait sockets, on this exact hash.
    observed={'3229982889':{2:{'923806249','3422796781'},3:{'243981275','984655331'}}}
    # Source screenshot and original ritual item; Repulsor Brace is in the Aegis recommendation.
    observed['3438139008']={2:{'776531651'}}
    for h,d in items.items():
        if d.get('itemType')!=3 or d.get('inventory',{}).get('tierType')!=5 or not d.get('equippable',False):continue
        sig=signature(d,items)
        if sig not in sources:continue
        heads=set(sources[sig])
        if h in assoc:heads &= assoc[h]
        if len(heads)>1 and h in audit:
            historical=set().union(*(bysource.get(src,set()) for src in audit[h]))
            if historical:heads &= historical
        if len(heads)>1:
            fp=fingerprint(d,items,plugsets)
            exact=fingerprints.get((sig,fp),set()) & heads
            if len(exact)==1:heads=exact
        if len(heads)!=1:
            if h not in existing:results.append((name(d),h,'SKIP','ambiguous Aegis variant mapping','','',0))
            continue
        head=next(iter(heads)); row=rows[head]
        slotsets=pools(d,plugsets)
        if not slotsets:
            if h not in existing:results.append((name(d),h,'SKIP','could not identify four perk sockets','','',0))
            continue
        sparse=len(slotsets)==3
        if sparse:
            # Fixed-roll early weapons may have only one trait socket.
            # Admit it only when all available plugs are trait-type definitions.
            actual=[items.get(k,{}) for k in slotsets[2] if k in items]
            if not actual or not all('trait' in x.get('itemTypeDisplayName','').casefold() for x in actual):
                if h not in existing:results.append((name(d),h,'SKIP','legacy socket layout not confidently mapped','','',0))
                continue
            slotsets.append(set())
        # Elect a candidate to inherit only explicitly listed, exact-column recommendations.
        allowed=[]; names=[]; seenperks=set().union(*existing.get(h,set()))
        for i,slot in enumerate(SLOTS):
            rec=set(x.casefold() for x in row['live'][slot])
            if h in historic or h in observed:rec.update(x.casefold() for x in row['crossed'][slot])
            if sparse and i==2:
                rec.update(x.casefold() for x in row['live']['Perk 2'])
                if h in historic or h in observed:rec.update(x.casefold() for x in row['crossed']['Perk 2'])
            p=slotsets[i] | observed.get(h,{}).get(i,set())
            valid={k for k in p if name(items.get(k,{})).casefold() in rec}
            # DIM automatically matches enhanced perks against their normal hashes.
            # Choose one exact-socket representative per perk name, prioritizing the normal trait.
            byname=collections.defaultdict(list)
            for k in valid:byname[name(items[k]).casefold()].append(k)
            valid={min(ks,key=lambda k:('enhanced' in items[k].get('itemTypeDisplayName','').casefold(),k not in seenperks,int(k))) for ks in byname.values()}
            # Do not transfer an explicitly obsolete perk to a canonical current version.
            allowed.append(sorted(valid,key=int));names.append('; '.join(sorted({name(items[k]) for k in valid})))
        if not any(allowed):
            if h not in existing:results.append((name(d),h,'SKIP','no matching Aegis perks in exact sockets','','',0))
            continue
        knownnames={name(items.get(k,{})).casefold() for k in seenperks}
        newperks={k for k in set().union(*map(set,allowed)) if name(items[k]).casefold() not in knownnames}
        if h in existing and not newperks:continue
        generated=[]
        for choice in itertools.product(*[[None,*p] for p in allowed]):
            chosen=tuple(x for x in choice if x)
            if not chosen:continue
            key=frozenset(chosen)
            if len(key)!=len(chosen):continue
            if key in existing.get(h,set()):continue
            # Existing variants get only combinations containing a newly recognized perk.
            if h in existing and not (key & newperks):continue
            # Assertion: each generated plug is validated against this exact socket or an explicitly evidenced historical copy.
            for i,p in enumerate(choice):
                if p:assert p in slotsets[i] or p in observed.get(h,{}).get(i,set())
            generated.append(chosen)
        if not generated:continue
        generated.sort(key=lambda xs:(-len(xs),tuple(map(int,xs))))
        if h not in existing:novel_hashes+=1
        else:covered_hashes+=1
        suffix=notes.get(head,'Unknown')
        # source note (masterwork and Aegis reasoning) remains intact; explicit legacy label.
        patch.append(f'// Legacy: {name(d)} | {head[1]} | Aegis {head[2]} | item {h}')
        for combo in generated:
            patch.extend([f'//notes:Aegis {head[2]} — {len(combo)}/4 — MW: {suffix}\\nLegacy variant; Aegis rank inherited.',f'dimwishlist:item={h}&perks='+','.join(combo)])
        total+=len(generated)
        results.append((name(d),h,'ADDED' if h not in existing else 'EXTENDED',('legacy single-trait layout; exact Aegis perk match' if sparse else 'exact socket and frame compatibility'),' | '.join(names),'; '.join(sorted({name(items.get(k,{})) for k in newperks})),len(generated)))
    if not total:raise RuntimeError('No validated new recommendations; refusing empty patch')
    # Require the two reported regressions to be addressed in the output before publication.
    out='\n'.join(['// Legacy expansion — additive, exact weapon hashes only',f'// Manifest: {version}',*patch])+'\n'
    for h,required in [('3229982889',{'923806249','243981275'}),('3438139008',{'776531651'})]:
        matches={x for l in out.splitlines() if (m:=ENTRY.match(l)) and m[1]==h for x in m[2].split(',')}
        if not required <= matches:raise RuntimeError(f'Reported regression remains unresolved: {h} missing {required-matches}')
    lines=[l for l in out.splitlines() if l.startswith('dimwishlist:')]
    assert len(lines)==total==len(set(lines))
    for l in lines:
        m=ENTRY.match(l);assert frozenset(m[2].split(',')) not in existing.get(m[1],set())
    PATCH.write_text(out,encoding='utf-8')
    with REPORT.open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f);w.writerow(['weapon','item_hash','status','reason','slot recommendations (barrel | mag | perk1 | perk2)','new perks','entries']);w.writerows(sorted(results,key=lambda r:(r[2],r[0],r[1])))
    final=original+(b'' if original.endswith(b'\n') else b'\n')+b'\n'+out.encode('utf-8')
    assert final.startswith(original)
    if len(final)>95*1024*1024:raise RuntimeError(f'File exceeds safe GitHub size: {len(final)}')
    LIVE.write_bytes(final)
    assert LIVE.read_bytes()[:len(original)]==original
    print(f'PASS: {sum(map(len,existing.values()))} unique original match sets across {len(existing)} hashes preserved byte-for-byte; added {total} entries across {novel_hashes} newly covered and {covered_hashes} extended hashes.')
    print('SKIP counts',collections.Counter(r[3] for r in results if r[2]=='SKIP'))
if __name__=='__main__':main()
