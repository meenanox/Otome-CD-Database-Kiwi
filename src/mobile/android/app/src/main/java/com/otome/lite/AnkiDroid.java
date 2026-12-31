package com.otome.lite;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.Uri;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

/**
 * AnkiDroid's own API (its FlashCardsContract content provider), for phone/anki.py: note types, decks,
 * media, finding and adding notes. Python calls these on its own thread; nothing here touches the UI.
 * Lists come back as JSON text.
 */
public class AnkiDroid {
    static final String PACKAGE = "com.ichi2.anki";
    static final String PERMISSION = "com.ichi2.anki.permission.READ_WRITE_DATABASE";
    private static final Uri BASE = Uri.parse("content://com.ichi2.anki.flashcards");
    private static final Uri NOTES = Uri.withAppendedPath(BASE, "notes");
    private static final Uri MODELS = Uri.withAppendedPath(BASE, "models");
    private static final Uri DECKS = Uri.withAppendedPath(BASE, "decks");
    private static final Uri MEDIA = Uri.withAppendedPath(BASE, "media");
    private static final String SEP = "\u001f";

    private final Context ctx;
    private final ContentResolver cr;

    AnkiDroid(Context ctx) {
        this.ctx = ctx.getApplicationContext();
        this.cr = this.ctx.getContentResolver();
    }

    boolean installed() {
        try {
            ctx.getPackageManager().getPackageInfo(PACKAGE, 0);
            return true;
        } catch (PackageManager.NameNotFoundException e) {
            return false;
        }
    }

    boolean permitted() {
        return ctx.checkSelfPermission(PERMISSION) == PackageManager.PERMISSION_GRANTED;
    }

    public String status() {
        return "{\"installed\":" + installed() + ",\"permission\":" + (installed() && permitted()) + "}";
    }

    private static String[] split(String flds) {
        return (flds == null ? "" : flds).split(SEP, -1);
    }

    /** [{id, name, fields: [...]}] */
    public String models() throws Exception {
        JSONArray out = new JSONArray();
        try (Cursor c = cr.query(MODELS, new String[]{"_id", "name", "field_names"}, null, null, null)) {
            if (c == null) throw new Exception("AnkiDroid didn't answer (is its API turned on in AnkiDroid's settings → Advanced?)");
            while (c.moveToNext()) {
                JSONArray f = new JSONArray();
                for (String n : split(c.getString(2))) f.put(n);
                out.put(new JSONObject().put("id", c.getLong(0)).put("name", c.getString(1)).put("fields", f));
            }
        }
        return out.toString();
    }

    /** The deck's id, made when it isn't there yet. */
    public long deckId(String name) throws Exception {
        try (Cursor c = cr.query(DECKS, new String[]{"deck_id", "deck_name"}, null, null, null)) {
            while (c != null && c.moveToNext()) {
                if (name.equals(c.getString(1))) return c.getLong(0);
            }
        }
        ContentValues v = new ContentValues();
        v.put("deck_name", name);
        Uri made = cr.insert(DECKS, v);
        if (made == null) throw new Exception("AnkiDroid didn't make the deck " + name);
        return Long.parseLong(made.getLastPathSegment());
    }

    /** Copy one file into AnkiDroid's media; returns the name AnkiDroid stored it under. */
    public String addMedia(String path, String preferredName, String mime) throws Exception {
        Uri share = MediaShare.uriFor(ctx, new File(path), mime);
        ctx.grantUriPermission(PACKAGE, share, Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try {
            ContentValues v = new ContentValues();
            v.put("file_uri", share.toString());
            v.put("preferred_name", preferredName);
            Uri res = cr.insert(MEDIA, v);
            if (res == null) return "";
            return new File(res.getPath()).getName();
        } finally {
            ctx.revokeUriPermission(share, Intent.FLAG_GRANT_READ_URI_PERMISSION);
        }
    }

    /** Notes for an Anki search, like the browser's: [{id, fields: [...], tags: [...]}] */
    public String findNotes(String query) throws Exception {
        JSONArray out = new JSONArray();
        try (Cursor c = cr.query(NOTES, new String[]{"_id", "flds", "tags"}, query, null, null)) {
            while (c != null && c.moveToNext()) {
                JSONArray f = new JSONArray(), t = new JSONArray();
                for (String x : split(c.getString(1))) f.put(x);
                for (String x : (c.getString(2) == null ? "" : c.getString(2)).trim().split("\\s+")) {
                    if (!x.isEmpty()) t.put(x);
                }
                out.put(new JSONObject().put("id", c.getLong(0)).put("fields", f).put("tags", t));
            }
        }
        return out.toString();
    }

    private static String join(String json) throws Exception {
        JSONArray a = new JSONArray(json);
        List<String> parts = new ArrayList<>();
        for (int i = 0; i < a.length(); i++) parts.add(a.optString(i, ""));
        return String.join(SEP, parts);
    }

    private static String tags(String json) throws Exception {
        JSONArray a = new JSONArray(json);
        StringBuilder b = new StringBuilder(" ");
        for (int i = 0; i < a.length(); i++) b.append(a.getString(i).replace(' ', '_')).append(' ');
        return b.toString();
    }

    /** Add a note of this note type (fields in its order), its cards in the deck. Returns the note id. */
    public long addNote(long modelId, long deckId, String fieldsJson, String tagsJson) throws Exception {
        ContentValues v = new ContentValues();
        v.put("mid", modelId);
        v.put("flds", join(fieldsJson));
        v.put("tags", tags(tagsJson));
        Uri note = cr.insert(NOTES, v);
        if (note == null) return -1;
        long id = Long.parseLong(note.getLastPathSegment());
        moveCards(id, deckId);
        return id;
    }

    public void updateNote(long id, String fieldsJson, String tagsJson) throws Exception {
        Uri note = Uri.withAppendedPath(NOTES, Long.toString(id));
        ContentValues v = new ContentValues();
        v.put("flds", join(fieldsJson));
        cr.update(note, v, null, null);
        v = new ContentValues();
        v.put("tags", tags(tagsJson));
        cr.update(note, v, null, null);
    }

    /** Put the note's cards in the deck (AnkiDroid adds new cards to the note type's own deck). */
    public void moveCards(long noteId, long deckId) throws Exception {
        Uri cards = Uri.withAppendedPath(Uri.withAppendedPath(NOTES, Long.toString(noteId)), "cards");
        List<String> ords = new ArrayList<>();
        try (Cursor c = cr.query(cards, new String[]{"ord", "deck_id"}, null, null, null)) {
            while (c != null && c.moveToNext()) {
                if (c.getLong(1) != deckId) ords.add(c.getString(0));
            }
        }
        for (String ord : ords) {
            ContentValues v = new ContentValues();
            v.put("deck_id", deckId);
            cr.update(Uri.withAppendedPath(cards, ord), v, null, null);
        }
    }
}
