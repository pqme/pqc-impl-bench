"""Check that neither side of the LoRA model silently follows a moving revision."""
from vector_rag import embeddings
from vector_rag.config import Settings


def test_loads_pinned_base_adapter_and_processor(monkeypatch):
    calls = []
    class Model:
        def load_adapter(self, name, **kw): calls.append(('adapter', name, kw))
        def eval(self): return self
    model = Model()
    def load_base(name, **kw):
        calls.append(('base', name, kw))
        return model
    def load_processor(name, **kw):
        calls.append(('processor', name, kw))
        return object()
    monkeypatch.setattr(embeddings, '_pick_device', lambda: 'cpu')
    monkeypatch.setattr(embeddings.ColQwen2, 'from_pretrained', load_base)
    monkeypatch.setattr(embeddings.ColQwen2Processor, 'from_pretrained', load_processor)
    def snapshot(name, **kw):
        calls.append(('snapshot', name, kw))
        return '/cache/' + name.split('/')[-1]
    monkeypatch.setattr(embeddings, 'snapshot_download', snapshot)
    settings = Settings()
    embeddings.ColQwen2Embedder(settings)
    assert [(c[1], c[2]['revision']) for c in calls if c[0] == 'snapshot'] == [
        (settings.colpali_base_model, settings.colpali_base_revision),
        (settings.colpali_model, settings.colpali_revision),
    ]
    loads = [c for c in calls if c[0] != 'snapshot']
    assert [c[1] for c in loads] == ['/cache/colqwen2-base', '/cache/colqwen2-v1.0', '/cache/colqwen2-v1.0']
    assert loads[0][2]['torch_dtype'] == embeddings.torch.bfloat16
    assert loads[0][2]['local_files_only'] is True
    assert loads[2][2]['local_files_only'] is True
    assert len(settings.colpali_revision) == len(settings.colpali_base_revision) == 40
