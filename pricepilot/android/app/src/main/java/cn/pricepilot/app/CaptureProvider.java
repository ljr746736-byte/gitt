package cn.pricepilot.app;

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
import java.util.UUID;

/** A camera receives temporary permission to write to one capture in the app cache. */
public final class CaptureProvider extends ContentProvider {
    static Uri newPhoto(Context context) {
        return new Uri.Builder().scheme("content").authority(context.getPackageName()+".capture")
                .appendPath(UUID.randomUUID().toString()+".jpg").build();
    }
    static File file(Context context, Uri uri) {
        String name=uri.getLastPathSegment();
        if (!"content".equals(uri.getScheme()) || !(context.getPackageName()+".capture").equals(uri.getAuthority())
                || uri.getPathSegments().size()!=1 || name==null || !name.matches("[0-9a-f-]{36}\\.jpg"))
            throw new IllegalArgumentException("Unexpected image");
        File dir=new File(context.getCacheDir(),"camera");
        dir.mkdirs();
        return new File(dir,name);
    }
    @Override public boolean onCreate(){return true;}
    @Override public String getType(Uri uri){file(getContext(),uri);return "image/jpeg";}
    @Override public ParcelFileDescriptor openFile(Uri uri,String mode) throws FileNotFoundException {
        return ParcelFileDescriptor.open(file(getContext(),uri),ParcelFileDescriptor.parseMode(mode));
    }
    @Override public Cursor query(Uri uri,String[] projection,String selection,String[] args,String order) {
        File photo=file(getContext(),uri);
        String[] columns=projection==null?new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE}:projection;
        MatrixCursor cursor=new MatrixCursor(columns,1);
        MatrixCursor.RowBuilder row=cursor.newRow();
        for(String col:columns)row.add(OpenableColumns.DISPLAY_NAME.equals(col)?photo.getName():OpenableColumns.SIZE.equals(col)?Long.valueOf(photo.length()):null);
        return cursor;
    }
    @Override public Uri insert(Uri uri,ContentValues v){throw new UnsupportedOperationException();}
    @Override public int update(Uri uri,ContentValues v,String s,String[] a){throw new UnsupportedOperationException();}
    @Override public int delete(Uri uri,String s,String[] a){throw new UnsupportedOperationException();}
}
