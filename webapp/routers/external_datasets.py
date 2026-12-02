"""Read-only source dataset browsing; media are confined to configured roots."""
import mimetypes

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from .. import external_datasets as views
from ..common import media_response, render

router = APIRouter()


async def _read(function, *args, **kwargs):
    try:
        return await run_in_threadpool(function, *args, **kwargs)
    except FileNotFoundError as exc:
        raise HTTPException(404, '数据集或预览文件不存在') from exc
    except (ValueError, KeyError, OSError, NotImplementedError) as exc:
        raise HTTPException(422, '数据文件暂时无法读取，请检查格式或文件完整性') from exc


@router.get('/datasets/source/{source_id}', response_class=HTMLResponse)
async def source_page(request: Request, source_id: str):
    item = await _read(views.source, source_id)
    return render(request, 'datasets', 'external_dataset.html', source=item, description=views.DESCRIPTIONS[source_id])


@router.get('/api/datasets/catalog/{source_id}/browse')
async def source_browse(source_id: str, partition: str = Query('', max_length=120),
                        group: str = Query('', max_length=300), emotion: str = Query('', max_length=80),
                        query: str = Query('', max_length=200), offset: int = Query(0, ge=0),
                        limit: int = Query(30, ge=1, le=100)):
    return await _read(views.browse, source_id, partition, group, emotion, query, offset, limit)


@router.get('/api/datasets/catalog/{source_id}/media/{token}')
async def source_media(request: Request, source_id: str, token: str):
    path = await _read(views.file_for, source_id, token, views.MEDIA)
    return media_response(path, request, mimetypes.guess_type(path.name)[0] or 'application/octet-stream')


@router.get('/api/datasets/catalog/{source_id}/text/{token}')
async def source_text(source_id: str, token: str):
    return await _read(views.text_preview, source_id, token)


@router.get('/api/datasets/catalog/seed-iv/mat/{token}')
async def source_mat(token: str, variable: str = Query('', max_length=120),
                     channel: int = Query(0, ge=0, le=1024), band: int = Query(0, ge=0, le=128)):
    return await _read(views.mat_preview, token, variable, channel, band)
