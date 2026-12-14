"""C07 offline verifier. Never regenerate into the app, never search the host, no terms in output."""
from pathlib import Path
import os,sys,importlib.util,tempfile,json,hashlib
import yaml
root=Path(__file__).resolve().parent.parent
runtime=root/'runtime'; source=root/'portable'/'regeneration-input'/'04-人味协议与话术对照.v3.md'
def h(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    if not source.is_file():raise SystemExit('Packaged v3 generator input is missing; no host fallback.')
    file=runtime/'scripts'/'gen_lexicon.py';spec=importlib.util.spec_from_file_location('_frozen_lexicon_builder',file)
    g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
    out=Path(tempfile.mkdtemp(prefix='mindtrace-lexicon-check-'))
    # Rebind all I/O locations before any generator function. Only isolated temp files can be emitted.
    g.PROJECT=str(runtime);g.SPEC=g.SPEC_V3=str(source);g.SPEC_V2=str(out/'unused-v2.md')
    g.ROLE_SPLIT_DIRS=[str(runtime/'spec'/'prompts')]
    g.ROLE_SPLIT_FILES={k:v[:-3]+'.v2.md' for k,v in g.ROLE_SPLIT_FILES.items()}
    g.BUNDLE_FILE=str(out/'no-external-fallback')
    g.OUT_YAML=str(out/'comparison.yaml');g.OUT_BASE=str(out/'coverage.json');g.OUT_CONST=str(out/'module.py')
    blocks=g.load_blocks(g.SPEC);risk,forbid,groups,mode,roles,glance=g.build(blocks)
    g.emit_yaml(blocks,risk,forbid,groups,mode,roles,glance);g.emit_constants(forbid)
    actual=yaml.safe_load((runtime/'docs'/'asset-risk-lexicon.yaml').read_text(encoding='utf-8'))
    regenerated=yaml.safe_load(Path(g.OUT_YAML).read_text(encoding='utf-8'))
    fields={k:(actual[k]==regenerated[k]) for k in ['terms','context_rules']}
    equalModule=h(runtime/'src'/'lexicon_generated.py')==h(Path(g.OUT_CONST))
    normalizedModule=(runtime/'src'/'lexicon_generated.py').read_text(encoding='utf-8')==Path(g.OUT_CONST).read_text(encoding='utf-8')
    print(json.dumps({'module_equal_after_line_endings':normalizedModule,'scope':'offline verification, frozen outputs not replaced','terms':len(actual['terms']),'field_equal':fields,'generated_module_byte_equal':equalModule,'coverage_matrix_equal':actual['coverage_gap']==regenerated['coverage_gap'],'source_sha256':h(source),'comparison_output':str(out)},ensure_ascii=False))
    return 0 if all(fields.values()) and normalizedModule else 1
if __name__=='__main__':raise SystemExit(main())
