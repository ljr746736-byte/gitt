package cn.pricepilot.app;

import android.app.Activity;
import android.content.Intent;
import android.content.ActivityNotFoundException;
import android.speech.RecognizerIntent;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.widget.Toast;
import org.json.JSONObject;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.WindowManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.TextView;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private static final ExecutorService worker = Executors.newSingleThreadExecutor();
    private WebView view;
    private boolean closed;
    private TextView opening;
    private ValueCallback<Uri[]> photoCallback;
    private Uri cameraPhoto;
    private static final int PHOTO = 51, SPEECH = 52;

    public final class VoiceInput {
        @JavascriptInterface public void start() {
            runOnUiThread(() -> {
                Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
                intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
                intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-CN");
                try { startActivityForResult(intent, SPEECH); }
                catch (ActivityNotFoundException e) { Toast.makeText(MainActivity.this,"请使用输入法的麦克风口述",Toast.LENGTH_LONG).show(); }
            });
        }
    }
    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request,result,data);
        if (request==PHOTO && photoCallback!=null) {
            Uri uri = result==RESULT_OK && data!=null ? data.getData() : null;
            if (result==RESULT_OK && uri==null && cameraPhoto!=null && CaptureProvider.file(this,cameraPhoto).length()>0) uri=cameraPhoto;
            if(cameraPhoto!=null) revokeUriPermission(cameraPhoto,Intent.FLAG_GRANT_WRITE_URI_PERMISSION|Intent.FLAG_GRANT_READ_URI_PERMISSION);
            photoCallback.onReceiveValue(uri==null ? null : new Uri[]{uri});
            photoCallback=null;
        }
        if (request==SPEECH && result==RESULT_OK && data!=null && view!=null) {
            java.util.List<String> lines=data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
            if(lines!=null && !lines.isEmpty())view.evaluateJavascript("window.pricePilotDictated("+JSONObject.quote(lines.get(0))+")",null);
        }
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(Color.rgb(23,78,56));
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        opening = new TextView(this);
        opening.setGravity(Gravity.CENTER);
        opening.setText("正在打开定价AI…");
        setContentView(opening);
        worker.execute(() -> {
            try {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
                Python python = Python.getInstance();
                String html;
                try (InputStream source = getAssets().open("ui-v1.html");
                     ByteArrayOutputStream dest = new ByteArrayOutputStream()) {
                    byte[] buf = new byte[8192];
                    int n;
                    while ((n=source.read(buf))!=-1) dest.write(buf,0,n);
                    html = new String(dest.toByteArray(), StandardCharsets.UTF_8);
                }
                python.getModule("os").get("environ").callAttr("__setitem__", "SSL_CERT_FILE",
                    python.getModule("certifi").callAttr("where").toString());
                String url = python.getModule("native_host").callAttr("start",getFilesDir().getAbsolutePath(),html).toString();
                runOnUiThread(() -> { if (!closed) showPage(url); });
            } catch (Exception e) {
                android.util.Log.e("PricePilot","Local startup failed",e);
                runOnUiThread(() -> { if(!closed) opening.setText("本机服务未能启动。请关闭应用并重试。"); });
            }
        });
    }

    private void showPage(String url) {
        view = new WebView(this);
        view.getSettings().setJavaScriptEnabled(true);
        view.getSettings().setDomStorageEnabled(true);
        view.getSettings().setAllowFileAccess(false);
        view.getSettings().setAllowContentAccess(false);
        view.getSettings().setSaveFormData(false);
        if (android.os.Build.VERSION.SDK_INT >= 26) view.setImportantForAutofill(android.view.View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        Uri entry = Uri.parse(url);
        view.addJavascriptInterface(new VoiceInput(),"PricePilotVoice");
        view.setWebChromeClient(new WebChromeClient(){
            @Override public boolean onShowFileChooser(WebView w,ValueCallback<Uri[]> callback, FileChooserParams params) {
                if(photoCallback!=null)photoCallback.onReceiveValue(null);
                photoCallback=callback;
                Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE);
                if(cameraPhoto!=null)CaptureProvider.file(MainActivity.this,cameraPhoto).delete();
                cameraPhoto=CaptureProvider.newPhoto(MainActivity.this);
                Intent camera=new Intent(android.provider.MediaStore.ACTION_IMAGE_CAPTURE)
                    .putExtra(android.provider.MediaStore.EXTRA_OUTPUT,cameraPhoto)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
                camera.setClipData(android.content.ClipData.newRawUri("单据照片",cameraPhoto));
                Intent chooser=Intent.createChooser(intent,"拍摄或选择单据照片");
                chooser.putExtra(Intent.EXTRA_INITIAL_INTENTS,new android.os.Parcelable[]{camera});
                try { startActivityForResult(chooser,PHOTO); }
                catch(ActivityNotFoundException e) {photoCallback.onReceiveValue(null);photoCallback=null;}
                return true;
            }
        });
        view.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView w, WebResourceRequest req) {
                return !entry.equals(req.getUrl());
            }
        });
        android.widget.FrameLayout frame = new android.widget.FrameLayout(this);
        frame.setOnApplyWindowInsetsListener((w,insets)->{
            w.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(),insets.getSystemWindowInsetBottom());
            return insets;
        });
        frame.addView(view);
        setContentView(frame);
        view.loadUrl(url);
    }
    @Override public void onDestroy() {
        closed=true;
        if(photoCallback!=null){photoCallback.onReceiveValue(null);photoCallback=null;}
        if(cameraPhoto!=null)CaptureProvider.file(this,cameraPhoto).delete();
        if (view!=null) {view.stopLoading();view.destroy();}
        if (isFinishing()) worker.execute(() -> {
            if (Python.isStarted()) Python.getInstance().getModule("native_host").callAttr("stop");
        });
        super.onDestroy();
    }
}
