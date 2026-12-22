#!/usr/bin/env python3
"""Write an extended Samba Spotlight mapping file: Samba's own table plus the Finder "Kind" types it lacks
(public.movie, public.image, public.folder, com.adobe.pdf, ...). Without them Finder's Kind filter fails the
whole query. Usage: make_kind_mappings.py [samba_default.json] out.json"""
import json, sys
src = sys.argv[1] if len(sys.argv) > 2 else '/usr/share/samba/mdssvc/elasticsearch_mappings.json'
out = sys.argv[-1]
EXTRA = {
    'public.movie': 'video/*', 'public.video': 'video/*', 'public.audiovisual-content': 'video/* audio/*',
    'com.apple.quicktime-movie': 'video/quicktime', 'public.mpeg-4': 'video/mp4', 'public.avi': 'video/x-msvideo',
    'public.image': 'image/*', 'public.camera-raw-image': 'image/x-*', 'public.heic': 'image/heic',
    'com.adobe.raw-image': 'image/x-adobe-dng', 'com.adobe.photoshop-image': 'image/vnd.adobe.photoshop',
    'public.audio': 'audio/*', 'com.microsoft.waveform-audio': 'audio/wav', 'public.aiff-audio': 'audio/aiff',
    'public.aifc-audio': 'audio/aiff', 'public.folder': 'text/directory', 'public.directory': 'text/directory',
    'com.adobe.pdf': 'application/pdf', 'net.daringfireball.markdown': 'text/markdown', 'public.source-code': 'text/*',
    'public.zip-archive': 'application/zip',
    'public.presentation': 'application/vnd.oasis.opendocument.presentation '
                           'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    'public.spreadsheet': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet text/csv',
    'public.composite-content': 'application/pdf application/msword '
                                'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
}
m = json.load(open(src))
for k, v in EXTRA.items():
    m['mime_mappings'].setdefault(k, v)
m['attribute_mappings']['kMDItemUserTags'] = {'type': 'str', 'attribute': 'file.tags'}
json.dump(m, open(out, 'w'), indent=2)
print(f'wrote {out}: {len(m["mime_mappings"])} kinds')
