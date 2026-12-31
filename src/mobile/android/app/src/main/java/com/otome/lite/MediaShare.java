package com.otome.lite;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;

/**
 * Lends AnkiDroid one file at a time from this app's cache (a mined line's clip, the CD cover):
 * content://com.otome.lite.media/<name>?mime=audio/mpeg, readable only by an app it's granted to.
 */
public class MediaShare extends ContentProvider {
    static final String AUTHORITY = "com.otome.lite.media";

    static File dir(Context ctx) {
        File d = new File(ctx.getCacheDir(), "anki_media");
        d.mkdirs();
        return d;
    }

    static Uri uriFor(Context ctx, File f, String mime) throws FileNotFoundException {
        if (!f.getParentFile().equals(dir(ctx))) throw new FileNotFoundException("Not in the share folder: " + f);
        return new Uri.Builder().scheme("content").authority(AUTHORITY).appendPath(f.getName())
                .appendQueryParameter("mime", mime).build();
    }

    private File file(Uri uri) throws FileNotFoundException {
        String name = uri.getLastPathSegment();
        if (name == null || name.contains("/") || name.startsWith(".")) throw new FileNotFoundException();
        File f = new File(dir(getContext()), name);
        if (!f.isFile()) throw new FileNotFoundException(name);
        return f;
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public String getType(Uri uri) {
        String m = uri.getQueryParameter("mime");
        return m != null ? m : "application/octet-stream";
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        return ParcelFileDescriptor.open(file(uri), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] args, String sort) {
        try {
            File f = file(uri);
            MatrixCursor c = new MatrixCursor(new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE});
            c.addRow(new Object[]{f.getName(), f.length()});
            return c;
        } catch (FileNotFoundException e) {
            return null;
        }
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        return null;
    }

    @Override
    public int delete(Uri uri, String selection, String[] args) {
        return 0;
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] args) {
        return 0;
    }
}
