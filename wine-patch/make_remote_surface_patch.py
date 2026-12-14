#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-2.1-or-later
"""Applies the "remote window surfaces" change to a Wine 11.23 source tree (dlls/win32u + include/ntuser.h).

Usage: make_remote_surface_patch.py <wine source dir>
Edits the files in place and refuses (without touching anything) if an anchor is missing or not unique.
The unified diff of the result is shipped as 0002-win32u-Draw-into-top-level-windows-of-other-processes.patch.
"""
import pathlib
import sys

DCE_CODE = r'''
/*******************************************************************
 * Remote window surfaces.
 *
 * GDI output to a window whose top-level window belongs to another process can't use the
 * owner's window surface, and only some drivers can draw to such windows directly. Without
 * this, Chromium's GPU process presenting into the browser process's window draws nothing.
 *
 * The drawing process renders into a surface backed by a named shared memory section instead.
 * Flushing it posts WM_WINE_REMOTE_SURFACE_FLUSH to the top-level window; its owner maps the
 * section, copies the dirty pixels into its own window surface and flushes that.
 */

#define REMOTE_SURFACE_MAGIC        0x52535257  /* "WRSR" */
#define REMOTE_SURFACE_HEADER_SIZE  0x10000     /* header block, the pixels follow */
#define REMOTE_SURFACE_MAX_SIZE     0x4000
#define REMOTE_SURFACE_CACHE_SIZE   8
#define REMOTE_SURFACE_REPOST_MS    250         /* resend a flush message the owner didn't handle */
#define REMOTE_SURFACE_SPIN_MAX     10000

/* shared between the drawing process and the owner of the window */
struct remote_surface_shm
{
    UINT magic;
    UINT width;
    UINT height;
    UINT stride;       /* 32bpp top-down pixels at REMOTE_SURFACE_HEADER_SIZE */
    LONG lock;         /* spin lock for the fields below */
    LONG pending;      /* a flush message is in flight */
    UINT post_time;    /* tick count when it was posted */
    RECT dirty;        /* area the owner hasn't copied yet */
};

/* drawing process side */
struct remote_surface
{
    struct window_surface      header;
    struct list                entry;     /* entry in remote_surfaces */
    HWND                       toplevel;
    UINT64                     id;        /* unique even if the pid gets reused */
    HANDLE                     section;
    struct remote_surface_shm *shm;       /* separate view of the header block */
};

/* window owner side */
struct remote_surface_view
{
    struct list                entry;     /* entry in remote_surface_views */
    DWORD                      pid;
    UINT64                     id;
    UINT                       width;     /* validated copies of the shared header fields */
    UINT                       height;
    UINT                       stride;
    struct remote_surface_shm *shm;       /* view of the whole section */
};

static struct list remote_surfaces = LIST_INIT( remote_surfaces );
static struct list remote_surface_views = LIST_INIT( remote_surface_views );
static pthread_mutex_t remote_surfaces_lock = PTHREAD_MUTEX_INITIALIZER;

static BOOL use_remote_surfaces(void)
{
    static int enabled = -1;

    if (enabled == -1)
    {
        const char *env = getenv( "WINE_REMOTE_SURFACES" );
        enabled = !env || atoi( env );
    }
    return enabled;
}

static void remote_surface_shm_lock( struct remote_surface_shm *shm )
{
    UINT spins = 0;

    /* the other process may have died holding the lock: take it over after a while */
    while (InterlockedCompareExchange( &shm->lock, 1, 0 ) && ++spins < REMOTE_SURFACE_SPIN_MAX)
        NtYieldExecution();
}

static void remote_surface_shm_unlock( struct remote_surface_shm *shm )
{
    InterlockedExchange( &shm->lock, 0 );
}

static void init_remote_surface_name( DWORD pid, UINT64 id, WCHAR *bufferW, UNICODE_STRING *name )
{
    char buffer[MAX_PATH];

    snprintf( buffer, ARRAY_SIZE(buffer), "\\Sessions\\%u\\BaseNamedObjects\\__wine_remote_surface_%04x_%016llx",
              (int)RtlGetCurrentPeb()->SessionId, (int)pid, (unsigned long long)id );
    name->Buffer = bufferW;
    name->MaximumLength = asciiz_to_unicode( bufferW, buffer );
    name->Length = name->MaximumLength - sizeof(WCHAR);
}

static struct remote_surface *impl_from_window_surface( struct window_surface *window_surface )
{
    return CONTAINING_RECORD( window_surface, struct remote_surface, header );
}

static void remote_surface_set_clip( struct window_surface *window_surface, const RECT *rects, UINT count )
{
}

static BOOL remote_surface_flush( struct window_surface *window_surface, const RECT *rect, const RECT *dirty,
                                  const BITMAPINFO *color_info, const void *color_bits, BOOL shape_changed,
                                  const BITMAPINFO *shape_info, const void *shape_bits )
{
    struct remote_surface *surface = impl_from_window_surface( window_surface );
    struct remote_surface_shm *shm = surface->shm;
    RECT bounds = {0, 0, shm->width, shm->height};
    UINT now = NtGetTickCount();
    DWORD error;
    BOOL post;

    /* the exact bounds, dirty is aligned for the shape bitmap and would overwrite the owner's pixels */
    if (!intersect_rect( &bounds, &bounds, &window_surface->bounds )) return TRUE;

    remote_surface_shm_lock( shm );
    add_bounds_rect( &shm->dirty, &bounds );
    /* the owner picks up the new area with the pending message, unless that got lost */
    if ((post = !shm->pending || now - shm->post_time > REMOTE_SURFACE_REPOST_MS))
    {
        shm->pending = 1;
        shm->post_time = now;
    }
    remote_surface_shm_unlock( shm );

    if (!post) return TRUE;

    TRACE( "toplevel %p id %#llx dirty %s\n", surface->toplevel, (unsigned long long)surface->id,
           wine_dbgstr_rect( &bounds ) );
    error = RtlGetLastWin32Error();
    if (!NtUserPostMessage( surface->toplevel, WM_WINE_REMOTE_SURFACE_FLUSH, GetCurrentProcessId(), surface->id ))
    {
        WARN( "failed to notify %p, error %u\n", surface->toplevel, (int)RtlGetLastWin32Error() );
        InterlockedExchange( &shm->pending, 0 );
    }
    RtlSetLastWin32Error( error );
    return TRUE;
}

static void remote_surface_destroy( struct window_surface *window_surface )
{
    struct remote_surface *surface = impl_from_window_surface( window_surface );

    TRACE( "freeing %p toplevel %p id %#llx\n", surface, surface->toplevel, (unsigned long long)surface->id );
    surface->shm->magic = 0;  /* tells the owner to drop its view */
    NtUnmapViewOfSection( GetCurrentProcess(), surface->shm );
    NtClose( surface->section );
}

static const struct window_surface_funcs remote_surface_funcs =
{
    .size = sizeof(struct remote_surface),
    .set_clip = remote_surface_set_clip,
    .flush = remote_surface_flush,
    .destroy = remote_surface_destroy
};

/* remote_surfaces_lock must be held */
static struct remote_surface *create_remote_surface( HWND toplevel, UINT width, UINT height )
{
    static UINT64 last_id;
    char buffer[FIELD_OFFSET( BITMAPINFO, bmiColors[256] )];
    BITMAPINFO *info = (BITMAPINFO *)buffer;
    struct remote_surface_shm *shm = NULL;
    struct window_surface *window_surface;
    struct remote_surface *surface;
    RECT rect = {0, 0, width, height};
    LARGE_INTEGER size, offset = {{0}};
    SIZE_T view_size = sizeof(*shm);
    OBJECT_ATTRIBUTES attr;
    WCHAR nameW[MAX_PATH];
    UNICODE_STRING name;
    HANDLE section;
    HBITMAP bitmap;
    UINT64 id;

    memset( info, 0, sizeof(*info) );
    info->bmiHeader.biSize        = sizeof(info->bmiHeader);
    info->bmiHeader.biWidth       = width;
    info->bmiHeader.biHeight      = -(int)height; /* top-down */
    info->bmiHeader.biPlanes      = 1;
    info->bmiHeader.biBitCount    = 32;
    info->bmiHeader.biSizeImage   = get_dib_image_size( info );
    info->bmiHeader.biCompression = BI_RGB;

    if (!last_id)
    {
        /* start from the time, a later process with the same pid must not reuse the ids */
        NtQuerySystemTime( &size );
        last_id = (UINT64)(UINT)(size.QuadPart / 10000) << 32;
    }
    id = ++last_id;

    init_remote_surface_name( GetCurrentProcessId(), id, nameW, &name );
    InitializeObjectAttributes( &attr, &name, 0, NULL, NULL );
    size.QuadPart = REMOTE_SURFACE_HEADER_SIZE + info->bmiHeader.biSizeImage;
    if (NtCreateSection( &section, SECTION_ALL_ACCESS, &attr, &size, PAGE_READWRITE, SEC_COMMIT, 0 )) return NULL;

    if (NtMapViewOfSection( section, GetCurrentProcess(), (void **)&shm, 0, 0, &offset, &view_size,
                            ViewShare, 0, PAGE_READWRITE ))
    {
        NtClose( section );
        return NULL;
    }
    shm->width = width;
    shm->height = height;
    shm->stride = info->bmiHeader.biSizeImage / height;
    reset_bounds( &shm->dirty );
    shm->magic = REMOTE_SURFACE_MAGIC;

    if (!(bitmap = NtGdiCreateDIBSection( 0, section, REMOTE_SURFACE_HEADER_SIZE, info, DIB_RGB_COLORS, 0, 0, 0, NULL )))
        goto failed;
    if (!(window_surface = window_surface_create( &remote_surface_funcs, toplevel, &rect, info, bitmap )))
    {
        NtGdiDeleteObjectApp( bitmap );
        goto failed;
    }

    surface = impl_from_window_surface( window_surface );
    surface->toplevel = toplevel;
    surface->id = id;
    surface->section = section;
    surface->shm = shm;

    TRACE( "created %p for toplevel %p id %#llx size %ux%u\n", surface, toplevel, (unsigned long long)id, width, height );
    return surface;

failed:
    NtUnmapViewOfSection( GetCurrentProcess(), shm );
    NtClose( section );
    return NULL;
}

/* remote_surfaces_lock must be held */
static void release_remote_surface( struct remote_surface *surface )
{
    list_remove( &surface->entry );
    register_window_surface( &surface->header, NULL );
    window_surface_release( &surface->header );
}

/* get a surface to draw into the window surface of a top-level window of another process */
static struct window_surface *get_remote_window_surface( HWND toplevel, const RECT *top_rect )
{
    UINT width = top_rect->right - top_rect->left, height = top_rect->bottom - top_rect->top, count = 0;
    struct remote_surface *surface, *next;

    if (!width || !height || width > REMOTE_SURFACE_MAX_SIZE || height > REMOTE_SURFACE_MAX_SIZE) return NULL;

    pthread_mutex_lock( &remote_surfaces_lock );

    LIST_FOR_EACH_ENTRY( surface, &remote_surfaces, struct remote_surface, entry )
    {
        if (surface->toplevel != toplevel || surface->shm->width != width || surface->shm->height != height)
            continue;
        list_remove( &surface->entry );
        list_add_head( &remote_surfaces, &surface->entry );
        window_surface_add_ref( &surface->header );
        pthread_mutex_unlock( &remote_surfaces_lock );
        return &surface->header;
    }

    /* drop stale surfaces: other sizes of this window and the least recently used ones */
    LIST_FOR_EACH_ENTRY_SAFE( surface, next, &remote_surfaces, struct remote_surface, entry )
    {
        if (surface->toplevel == toplevel || ++count >= REMOTE_SURFACE_CACHE_SIZE)
            release_remote_surface( surface );
    }

    if ((surface = create_remote_surface( toplevel, width, height )))
    {
        list_add_head( &remote_surfaces, &surface->entry );
        register_window_surface( NULL, &surface->header );  /* flushed when idle */
        window_surface_add_ref( &surface->header );
    }

    pthread_mutex_unlock( &remote_surfaces_lock );
    return surface ? &surface->header : NULL;
}

/* remote_surfaces_lock must be held */
static void free_remote_surface_view( struct remote_surface_view *view )
{
    list_remove( &view->entry );
    NtUnmapViewOfSection( GetCurrentProcess(), view->shm );
    free( view );
}

/* remote_surfaces_lock must be held */
static struct remote_surface_view *get_remote_surface_view( DWORD pid, UINT64 id )
{
    struct remote_surface_view *view, *next;
    struct remote_surface_shm *shm = NULL;
    LARGE_INTEGER offset = {{0}};
    OBJECT_ATTRIBUTES attr;
    WCHAR nameW[MAX_PATH];
    UNICODE_STRING name;
    SIZE_T size = 0;
    HANDLE section;
    UINT count = 0;

    LIST_FOR_EACH_ENTRY_SAFE( view, next, &remote_surface_views, struct remote_surface_view, entry )
    {
        if (view->shm->magic != REMOTE_SURFACE_MAGIC)  /* destroyed by the drawing process */
        {
            free_remote_surface_view( view );
            continue;
        }
        if (view->pid != pid || view->id != id) continue;
        list_remove( &view->entry );
        list_add_head( &remote_surface_views, &view->entry );
        return view;
    }

    init_remote_surface_name( pid, id, nameW, &name );
    InitializeObjectAttributes( &attr, &name, 0, NULL, NULL );
    if (NtOpenSection( &section, SECTION_MAP_READ | SECTION_MAP_WRITE, &attr )) return NULL;
    if (NtMapViewOfSection( section, GetCurrentProcess(), (void **)&shm, 0, 0, &offset, &size,
                            ViewShare, 0, PAGE_READWRITE ))
        shm = NULL;
    NtClose( section );
    if (!shm) return NULL;

    if (size < REMOTE_SURFACE_HEADER_SIZE || shm->magic != REMOTE_SURFACE_MAGIC ||
        !shm->width || !shm->height || shm->width > REMOTE_SURFACE_MAX_SIZE ||
        shm->height > REMOTE_SURFACE_MAX_SIZE || shm->stride < shm->width * 4 ||
        size < REMOTE_SURFACE_HEADER_SIZE + (SIZE_T)shm->stride * shm->height ||
        !(view = malloc( sizeof(*view) )))
    {
        NtUnmapViewOfSection( GetCurrentProcess(), shm );
        return NULL;
    }

    view->pid = pid;
    view->id = id;
    view->width = shm->width;
    view->height = shm->height;
    view->stride = shm->stride;
    view->shm = shm;
    list_add_head( &remote_surface_views, &view->entry );

    LIST_FOR_EACH_ENTRY_SAFE( view, next, &remote_surface_views, struct remote_surface_view, entry )
        if (++count > REMOTE_SURFACE_CACHE_SIZE) free_remote_surface_view( view );

    view = LIST_ENTRY( list_head( &remote_surface_views ), struct remote_surface_view, entry );
    TRACE( "mapped pid %04x id %#llx size %ux%u\n", (int)pid, (unsigned long long)id, view->width, view->height );
    return view;
}

/***********************************************************************
 *           flush_remote_surface
 *
 * Handler for WM_WINE_REMOTE_SURFACE_FLUSH, in the process owning the top-level window.
 */
LRESULT flush_remote_surface( HWND hwnd, DWORD pid, UINT64 id )
{
    char buffer[FIELD_OFFSET( BITMAPINFO, bmiColors[256] )];
    BITMAPINFO *info = (BITMAPINFO *)buffer;
    struct window_surface *surface = NULL;
    struct remote_surface_view *view;
    struct remote_surface_shm *shm;
    RECT dirty, rect;
    BOOL flush = FALSE;
    char *dst;
    WND *win;

    if (!(win = get_win_ptr( hwnd )) || win == WND_OTHER_PROCESS || win == WND_DESKTOP) return 0;
    if ((surface = win->surface)) window_surface_add_ref( surface );
    release_win_ptr( win );

    pthread_mutex_lock( &remote_surfaces_lock );

    if (!(view = get_remote_surface_view( pid, id )))
    {
        WARN( "hwnd %p: no surface for pid %04x id %#llx\n", hwnd, (int)pid, (unsigned long long)id );
        goto done;
    }
    shm = view->shm;

    remote_surface_shm_lock( shm );
    dirty = shm->dirty;
    reset_bounds( &shm->dirty );
    shm->pending = 0;
    remote_surface_shm_unlock( shm );

    if (!surface || surface == &dummy_surface || IsRectEmpty( &dirty )) goto done;

    window_surface_lock( surface );
    if ((dst = window_surface_get_color( surface, info )) && info->bmiHeader.biBitCount == 32 &&
        info->bmiHeader.biCompression == BI_RGB)
    {
        UINT width = info->bmiHeader.biWidth, height = abs( info->bmiHeader.biHeight );
        UINT dst_stride = info->bmiHeader.biSizeImage / height;
        const char *src = (const char *)shm + REMOTE_SURFACE_HEADER_SIZE;

        rect.left = rect.top = 0;
        rect.right = min( width, view->width );
        rect.bottom = min( height, view->height );
        if (intersect_rect( &dirty, &dirty, &rect ))
        {
            for (int y = dirty.top; y < dirty.bottom; y++)
            {
                UINT dst_y = info->bmiHeader.biHeight > 0 ? height - 1 - y : y;
                UINT *row = (UINT *)(dst + dst_y * dst_stride) + dirty.left;

                memcpy( row, src + y * view->stride + dirty.left * 4, (dirty.right - dirty.left) * 4 );
                /* GDI leaves alpha at 0, keep per-pixel alpha surfaces opaque */
                if (surface->alpha_mask)
                    for (int x = 0; x < dirty.right - dirty.left; x++) row[x] |= 0xff000000;
            }
            add_bounds_rect( &surface->bounds, &dirty );
            flush = TRUE;
        }
    }
    window_surface_unlock( surface );

    TRACE( "hwnd %p pid %04x id %#llx dirty %s\n", hwnd, (int)pid, (unsigned long long)id, wine_dbgstr_rect( &dirty ) );

done:
    pthread_mutex_unlock( &remote_surfaces_lock );
    if (flush) window_surface_flush( surface );
    if (surface) window_surface_release( surface );
    return 0;
}

/* the old surface is flushed only if requested, it's on the idle flush list anyway */
static void set_dce_remote_surface( struct dce *dce, struct window_surface *surface, BOOL flush )
{
    if (surface) window_surface_add_ref( surface );
    if (dce->remote)
    {
        if (flush) window_surface_flush( dce->remote );
        window_surface_release( dce->remote );
    }
    dce->remote = surface;
}
'''


def edit(path: pathlib.Path, pairs):
    text = path.read_text()
    for old, new in pairs:
        n = text.count(old)
        if n != 1:
            sys.exit(f"{path}: anchor found {n} times, expected once:\n{old}")
        text = text.replace(old, new, 1)
    return text


def main(root: str) -> None:
    root = pathlib.Path(root)
    out = {}

    out["include/ntuser.h"] = edit(root / "include/ntuser.h", [(
        "    WM_WINE_SETPIXELFORMAT,\n",
        "    WM_WINE_SETPIXELFORMAT,\n    WM_WINE_REMOTE_SURFACE_FLUSH,\n")])

    out["dlls/win32u/spy.c"] = edit(root / "dlls/win32u/spy.c", [
        ("#define SPY_MAX_WINEMSGNUM   (WM_WINE_SETPIXELFORMAT - WM_WINE_DESTROYWINDOW)",
         "#define SPY_MAX_WINEMSGNUM   (WM_WINE_REMOTE_SURFACE_FLUSH - WM_WINE_DESTROYWINDOW)"),
        ('    "WM_WINE_SETPIXELFORMAT",\n};',
         '    "WM_WINE_SETPIXELFORMAT",\n    "WM_WINE_REMOTE_SURFACE_FLUSH",\n};'),
    ])

    out["dlls/win32u/win32u_private.h"] = edit(root / "dlls/win32u/win32u_private.h", [(
        "extern void flush_window_surfaces( BOOL idle );\n",
        "extern void flush_window_surfaces( BOOL idle );\n"
        "extern LRESULT flush_remote_surface( HWND hwnd, DWORD pid, UINT64 id );\n")])

    out["dlls/win32u/message.c"] = edit(root / "dlls/win32u/message.c", [(
        "    case WM_WINE_SETPIXELFORMAT:\n        set_window_pixel_format( hwnd, wparam, lparam );\n        return 0;\n",
        "    case WM_WINE_SETPIXELFORMAT:\n        set_window_pixel_format( hwnd, wparam, lparam );\n        return 0;\n"
        "    case WM_WINE_REMOTE_SURFACE_FLUSH:\n        return flush_remote_surface( hwnd, wparam, lparam );\n")])

    out["dlls/win32u/dce.c"] = edit(root / "dlls/win32u/dce.c", [
        # dce keeps a reference to the remote surface selected in its DC
        ("    LONG        count;         /* usage count; 0 or 1 for cache DCEs, always 1 for window DCEs,\n"
         "                                  always >= 1 for class DCEs */\n};",
         "    LONG        count;         /* usage count; 0 or 1 for cache DCEs, always 1 for window DCEs,\n"
         "                                  always >= 1 for class DCEs */\n"
         "    struct window_surface *remote; /* remote surface selected in the DC */\n};"),
        # remote surface implementation, after flush_window_surfaces()
        ("        window_surface_flush( surface );\ndone:\n    pthread_mutex_unlock( &surfaces_lock );\n}\n",
         "        window_surface_flush( surface );\ndone:\n    pthread_mutex_unlock( &surfaces_lock );\n}\n" + DCE_CODE),
        # update_visible_region: use a remote surface for top-level windows of other processes
        ("static void update_visible_region( struct dce *dce )\n{\n    struct window_surface *surface = NULL;\n",
         "static void update_visible_region( struct dce *dce )\n{\n    struct window_surface *surface = NULL, *remote = NULL;\n"),
        ("            surface = win->surface;\n            if (surface) window_surface_add_ref( surface );\n"
         "            release_win_ptr( win );\n        }\n    }\n",
         "            surface = win->surface;\n            if (surface) window_surface_add_ref( surface );\n"
         "            release_win_ptr( win );\n        }\n"
         "        else if (win == WND_OTHER_PROCESS && use_remote_surfaces())\n"
         "            surface = remote = get_remote_window_surface( top_win, &top_rect );\n    }\n"
         "    set_dce_remote_surface( dce, remote, TRUE );\n"),
        # release_dce: drop the remote surface
        ("    if (!dce->hwnd) return;  /* already released */\n\n",
         "    if (!dce->hwnd) return;  /* already released */\n\n    set_dce_remote_surface( dce, NULL, FALSE );\n"),
        # delete_dce
        ("        list_remove( &dce->entry );\n        if (dce->clip_rgn) NtGdiDeleteObjectApp( dce->clip_rgn );\n        free( dce );\n",
         "        list_remove( &dce->entry );\n        if (dce->clip_rgn) NtGdiDeleteObjectApp( dce->clip_rgn );\n"
         "        set_dce_remote_surface( dce, NULL, FALSE );\n        free( dce );\n"),
        # alloc_dce
        ("    dce->hwnd      = 0;\n    dce->clip_rgn  = 0;\n    dce->flags     = 0;\n",
         "    dce->hwnd      = 0;\n    dce->clip_rgn  = 0;\n    dce->flags     = 0;\n    dce->remote    = NULL;\n"),
        # release_dc: present what was drawn into a remote surface
        ("    struct list drawables = LIST_INIT( drawables );\n    struct dce *dce;\n    BOOL ret = FALSE;\n",
         "    struct list drawables = LIST_INIT( drawables );\n    struct window_surface *remote = NULL;\n"
         "    struct dce *dce;\n    BOOL ret = FALSE;\n"),
        ("            set_dce_flags( dce->hdc, DCHF_DISABLEDC );\n        }\n        ret = TRUE;\n    }\n    user_unlock();\n",
         "            set_dce_flags( dce->hdc, DCHF_DISABLEDC );\n        }\n"
         "        if ((remote = dce->remote)) window_surface_add_ref( remote );\n"
         "        ret = TRUE;\n    }\n    user_unlock();\n\n"
         "    if (remote)\n    {\n        window_surface_flush( remote );\n        window_surface_release( remote );\n    }\n"),
    ])

    for rel, text in out.items():
        (root / rel).write_text(text)
    print("edited:", ", ".join(out))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
