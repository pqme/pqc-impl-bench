"""Restore the snapshot in an isolated Qdrant container and exercise pinned retrieval."""
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
from collections import Counter
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'vector-rag/src'))
from vector_rag.config import Settings
from vector_rag.server import corpus_info, make_handler
from vector_rag.rasterize import rasterize_corpus
from vector_rag.store import PageStore


def docker(*args):
    return subprocess.check_output(['docker',*args],text=True).strip()


def main():
    out=ROOT/'replication/release/retrieval';out.mkdir(parents=True,exist_ok=True)
    snapshot=ROOT/'vector-rag/pqc_specs-bf16.snapshot'
    name='pqc-release-qdrant-'+uuid.uuid4().hex[:10]
    report={'snapshot_sha256':hashlib.file_digest(snapshot.open('rb'),'sha256').hexdigest(),
            'historical_weights_note':'Revisions recovered from local cached main refs; original run metadata did not record revisions. This validates the release configuration, not retrospective proof of the original indexing weights.'}
    server=None
    try:
        docker('run','-d','--name',name,'-p','127.0.0.1::6333','qdrant/qdrant:v1.12.6')
        port=docker('port',name,'6333/tcp').rsplit(':',1)[1]
        url=f'http://127.0.0.1:{port}'
        for _ in range(30):
            try:
                urllib.request.urlopen(url+'/healthz',timeout=2).close();break
            except OSError:time.sleep(1)
        subprocess.run(['curl','--fail','--silent','--show-error','-X','POST',url+'/collections/pqc_specs/snapshots/upload?priority=snapshot', '-F',f'snapshot=@{snapshot}'],check=True,stdout=subprocess.DEVNULL)
        with tempfile.TemporaryDirectory(prefix='pqc-release-raster-') as tmp:
            settings=Settings(qdrant_url=url,corpus_dir=ROOT/'harness/specs',data_dir=Path(tmp))
            pages=rasterize_corpus(settings.corpus_dir,settings.image_dir,settings.raster_dpi)
            store=PageStore(url,None,'pqc_specs'); points=[];offset=None
            while True:
                batch,offset=store.client.scroll('pqc_specs',limit=100,offset=offset,with_payload=True,with_vectors=False)
                points.extend(batch)
                if offset is None:break
            expected={(p.doc_id,p.page_num) for p in pages}
            actual={(p.payload['doc_id'],p.payload['page_num']) for p in points}
            assert len(points)==len(expected)==182 and actual==expected
            page_text={(p.doc_id,p.page_num):p.text for p in pages}
            assert all(p.payload.get('text')==page_text[(p.payload['doc_id'],p.payload['page_num'])] for p in points)
            report['indexed_text_matches_locked_pdfs']=True
            report['absolute_payload_paths']=sum(Path(str(p.payload.get('image_path',''))).is_absolute() for p in points)
            info=corpus_info(settings)
            lock=json.loads((ROOT/'harness/specs/specs.lock.json').read_text())
            assert info['documents']=={Path(k).stem:v['pdf_sha256'] for k,v in lock['documents'].items()}
            server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(settings,info))
            threading.Thread(target=server.serve_forever,daemon=True).start()
            endpoint=f'http://127.0.0.1:{server.server_port}'
            report['info']=json.load(urllib.request.urlopen(endpoint+'/info'))
            print('Restored 182 pages; /info matches all locked PDFs.',flush=True)
            request=urllib.request.Request(endpoint+'/search',data=json.dumps({'query':'ML-KEM decapsulation key validation','docs':['FIPS-203-ML-KEM-final'],'k':3,'image':True}).encode(),headers={'Content-Type':'application/json'})
            result=json.load(urllib.request.urlopen(request,timeout=900))
            hits=result['results'];assert len(hits)==3 and all(h['doc']=='FIPS-203-ML-KEM-final' and h['image']['sha256'] for h in hits)
            report['query']=[{'doc':h['doc'],'page':h['page'],'score':h['score'],'image_sha256':h['image']['sha256']} for h in hits]
            report['status']='passed'
    except Exception as exc:
        report.update(status='failed',error=f'{type(exc).__name__}: {exc}')
    finally:
        if server:server.shutdown();server.server_close()
        subprocess.run(['docker','rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report['status'],flush=True)
    return int(report['status']!='passed')

if __name__=='__main__':raise SystemExit(main())
