"""Compatibility imports for existing SPT callers.

The implementation lives in app/ (application state and lifecycle) and api/ (HTTP endpoints).
These names are aliases of the original handlers registered by api; no alternate router or state exists here.
New code should import from the owning package.
"""

import os  # compatibility: existing callers can patch the same OS module

from .app.runtime import StudioServer, make_server
from .app.settings import APPEARANCE, MOTION_FRAMES, MOTION_LAYER, ROOT, TOOLS_WEB, UPLOAD_LIMIT, WRITER_ASSETS
from .app.studio import Deck, Studio, PROPOSAL_TTL, _digest, shape_handles
from .api.routing import ROUTES, _refusals, route
from .api.documents import (
    config,
    set_appearance,
    state,
    preview,
    motion,
    preview_morph,
    open_file,
    reveal,
    new_file,
    download,
    image,
    model_asset,
    add_model,
    add_image,
    uploads,
    upload,
    thumbnail,
    manage_upload,
    insert_uploads,
)
from .api.workspace import (
    save_status,
    checkpoint,
    saved,
    workspace,
    layout,
    preferences,
    recovery_list,
    recovery,
    _draft_body,
    draft_put,
    draft_close,
    draft_discard,
    _draft_row,
    drafts_list,
    draft_restore,
    home,
    home_favorite,
    home_clear,
    home_open,
    find_text,
    recovery_preview,
    _digests,
    recovery_compare,
)
from .api.authoring import (
    builtin_sound,
    media,
    add_sound,
    make_copy,
    data_import,
    data_preview,
    data_describe,
    shape_gallery,
    shape_keep,
    shape_drop,
    template_list,
    template_scene,
    template_export,
    template_import,
    template_manage,
    template_new,
    template_open,
    template_save,
    template_apply,
    edit,
    _nearest,
    copy,
    paste,
)
from .api.assistant import (
    assistant_status,
    read_document,
    add_outline,
    _outline_operations,
    review_slides,
    proofread,
    correct,
    privacy,
    history,
    assistant_local_history,
)
from .api.smart import (
    smart_inventory,
    smart_probe,
    smart_run,
    smart_document,
    smart_task,
    smart_cancel,
    smart_preview,
    smart_apply,
    smart_datasets,
    smart_dataset,
)
from .api.playback import (
    start_show,
    frame,
    control,
)

from .api.interactions import interaction_graph, interaction_validate, interaction_simulate
