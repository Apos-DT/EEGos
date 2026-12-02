"""Dataset parsing, bounded read-only previews and file confinement regressions."""
import base64
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from scipy.io import savemat
from auth_client import WorkspaceClient

from webapp import external_datasets as views
from webapp.main import app


def token(value):
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip('=')


class SourceBrowserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.patch = patch.multiple(views.catalog, EXTERNAL_DATA_DIR=self.root, SEED_IV_DIR=self.root/'seed')
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.addCleanup(views._index.cache_clear)
        self.client = WorkspaceClient(app)

    def write(self, name, text):
        p=self.root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(text,encoding='utf-8')
        return p

    def meld(self):
        self.write('meld/raw/annotations/train_sent_emo.csv',
                   'Dialogue_ID,Utterance_ID,Speaker,Utterance,Emotion,Sentiment\n0,0,A,<script>hello</script>,joy,positive\n0,1,B,No,sadness,negative\n1,0,A,Bye,neutral,neutral\n')
        self.write('meld/raw/annotations/dev_sent_emo.csv','Dialogue_ID,Utterance_ID,Speaker,Utterance,Emotion,Sentiment\n0,0,C,dev,neutral,neutral\n')
        self.write('meld/raw/train_splits/dia0_utt0.mp4','0123456789')

    def test_meld_filter_page_media_range_and_missing_clip(self):
        self.meld()
        data=self.client.get('/api/datasets/catalog/meld/browse?partition=train&group=dia0&limit=1').json()
        self.assertEqual(data['total'],2)
        self.assertEqual(data['summary']['samples'],4)
        self.assertEqual(len(data['rows']),1)
        media=data['rows'][0]['assets'][0]
        r=self.client.get('/api/datasets/catalog/meld/media/'+media['token'],headers={'Range':'bytes=2-5'})
        self.assertEqual(r.status_code,206)
        self.assertEqual(r.content,b'2345')
        self.assertEqual(r.headers['content-range'],'bytes 2-5/10')
        data=views.browse('meld',partition='train',emotion='sadness')
        self.assertEqual(data['total'],1)
        self.assertEqual(data['rows'][0]['media_note'],'未找到对应视频')
        self.assertEqual(views.browse('meld',query='dia0_utt0')['total'],2)

    def test_emory_scene_speakers_and_original_labels(self):
        data={'episodes':[{'episode_id':'s01_e01','scenes':[{'scene_id':'s01_e01_c01','utterances':[
            {'utterance_id':'u1','speakers':['A','B'],'transcript':'Hello','emotion':'Powerful'}]}]}]}
        self.write('emorynlp/raw/emotion-detection-fixture/json/emotion-detection-trn.json',json.dumps(data))
        row=views.browse('emorynlp',group='s01_e01_c01')['rows'][0]
        self.assertEqual(row['speaker'],'A, B')
        self.assertEqual(row['emotion'],'Powerful')
        self.assertEqual(row['partition'],'train')
        self.assertEqual(row['assets'],[])

    def test_iemocap_time_order_vad_transcript_and_audio(self):
        prefix='iemocap/raw/IEMOCAP_full_release/Session1'
        self.write(prefix+'/dialog/EmoEvaluation/Ses01F_impro01.txt',
                   '[2.0 - 3.0]\tSes01F_impro01_F000\tfru\t[2.5, 3, 4]\nC-E1: Other;\n[0.0 - 1.0]\tSes01F_impro01_M000\tneu\t[3, 3, 3]\n')
        self.write(prefix+'/dialog/transcriptions/Ses01F_impro01.txt',
                   'Ses01F_impro01_F000 [2.0-3.0]: first\nSes01F_impro01_M000 [0.0-1.0]: second\n')
        self.write(prefix+'/sentences/wav/Ses01F_impro01/Ses01F_impro01_F000.wav','wav')
        rows=views.browse('iemocap')['rows']
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]['text'],'second')
        self.assertEqual(rows[1]['emotion'],'fru')
        self.assertEqual(rows[1]['details']['V / A / D'],'2.5, 3, 4')
        self.assertEqual(rows[1]['assets'][0]['kind'],'audio')

    def test_seed_variable_shape_downsample_and_labels(self):
        path=self.root/'seed/eeg_raw_data/1/1_example.mat'
        path.parent.mkdir(parents=True)
        savemat(path,{'example_eeg1':np.arange(4000,dtype=float).reshape(2,2000)})
        row=views.browse('seed-iv')['rows'][0]
        data=views.mat_preview(row['id'],'example_eeg1',1)
        self.assertEqual(data['preview']['shape'],[2,2000])
        self.assertEqual(len(data['preview']['y']),800)
        self.assertEqual(data['preview']['y'][0],2000.)
        self.assertEqual(data['preview']['trial'],1)
        with self.assertRaises(ValueError):views.mat_preview(row['id'],'example_eeg1',4)
        self.assertEqual(self.client.get('/api/datasets/catalog/seed-iv/mat/'+row['id']+'?variable=missing').status_code,404)

    def test_noxi_empty_and_session_files_bounded_text(self):
        self.assertEqual(views.browse('noxi')['total'],0)
        self.write('noxi/raw/session01/expert.mp4','movie')
        self.write('noxi/raw/session01/engagement.csv','t,v\n'+'x'*20000)
        data=views.browse('noxi')
        self.assertEqual(data['total'],2)
        self.assertEqual(data['partitions'][0]['id'],'session01')
        preview=views.text_preview('noxi',token('session01/engagement.csv'))
        self.assertTrue(preview['truncated'])
        self.assertLessEqual(len(preview['text']),16384)

    def test_confinement_invalid_tokens_unknown_sources_and_query_bounds(self):
        self.meld()
        self.write('outside.mp4','private')
        for relative in ['../outside.mp4',str(self.root/'outside.mp4'),'annotations/train_sent_emo.csv']:
            r=self.client.get('/api/datasets/catalog/meld/media/'+token(relative))
            self.assertEqual(r.status_code,404)
        self.assertEqual(self.client.get('/api/datasets/catalog/meld/media/not~base64').status_code,404)
        self.assertEqual(self.client.get('/api/datasets/catalog/missing/browse').status_code,404)
        for query in ['limit=101','limit=0','offset=-1']:
            self.assertEqual(self.client.get('/api/datasets/catalog/meld/browse?'+query).status_code,422)
        self.assertEqual(self.client.post('/api/datasets/catalog/meld/browse').status_code,405)

    def test_index_invalidates_without_modifying_originals(self):
        self.meld()
        p=self.root/'meld/raw/annotations/train_sent_emo.csv'
        before={x.relative_to(self.root).as_posix():x.read_bytes() for x in self.root.rglob('*') if x.is_file()}
        views.browse('meld')
        after={x.relative_to(self.root).as_posix():x.read_bytes() for x in self.root.rglob('*') if x.is_file()}
        self.assertEqual(before,after)
        with p.open('a',encoding='utf-8') as f:f.write('1,1,A,New,joy,positive\n')
        self.assertEqual(views.browse('meld')['total'],5)

    def test_pages_and_catalog_browse_links(self):
        self.meld()
        for source in ['meld','emorynlp','iemocap','seed-iv','noxi']:
            response=self.client.get('/datasets/source/'+source)
            self.assertEqual(response.status_code,200)
            self.assertIn('只读浏览',response.text)
            self.assertIn('sourceBrowser',response.text)
        self.assertIn('/datasets/source/meld',self.client.get('/datasets').text)
        self.assertEqual(self.client.get('/datasets/source/unknown').status_code,404)
