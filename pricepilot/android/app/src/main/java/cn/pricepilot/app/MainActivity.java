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
import android.content.ClipData;
import java.util.ArrayList;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.WindowManager;
import android.view.View;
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
    private ValueCallback<Uri[]> fileCallback;
    private Uri cameraPhoto;
    private static final int CHOOSE_FILE = 51, SPEECH = 52;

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
        if (request==CHOOSE_FILE && fileCallback!=null) {
            ArrayList<Uri> selected = new ArrayList<>();
            if (result == RESULT_OK) {
                ClipData clip = data == null ? null : data.getClipData();
                if (clip != null) {
                    for (int i = 0; i < clip.getItemCount(); i++) {
                        addDocument(selected, clip.getItemAt(i).getUri());
                    }
                } else if (data != null) {
                    addDocument(selected, data.getData());
                }
                if (selected.isEmpty() && cameraPhoto != null && CaptureProvider.file(this,cameraPhoto).length() > 0) {
                    selected.add(cameraPhoto);
                }
            }
            if(cameraPhoto!=null) revokeUriPermission(cameraPhoto,Intent.FLAG_GRANT_WRITE_URI_PERMISSION|Intent.FLAG_GRANT_READ_URI_PERMISSION);
            fileCallback.onReceiveValue(selected.isEmpty() ? null : selected.toArray(new Uri[0]));
            fileCallback=null;
        }
        if (request==SPEECH && result==RESULT_OK && data!=null && view!=null) {
            java.util.List<String> lines=data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
            if(lines!=null && !lines.isEmpty())view.evaluateJavascript("window.pricePilotDictated("+JSONObject.quote(lines.get(0))+")",null);
        }
    }

    private void addDocument(ArrayList<Uri> selected, Uri uri) {
        if (uri != null && "content".equals(uri.getScheme()) &&
                !(getPackageName() + ".capture").equals(uri.getAuthority())) selected.add(uri);
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        int surface = Color.rgb(247,248,250);
        getWindow().setStatusBarColor(surface);
        int appearance = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
        if (android.os.Build.VERSION.SDK_INT >= 26) {
            getWindow().setNavigationBarColor(Color.WHITE);
            appearance |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        }
        getWindow().getDecorView().setSystemUiVisibility(appearance);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        opening = new TextView(this);
        opening.setGravity(Gravity.CENTER);
        opening.setBackgroundColor(surface);
        opening.setTextColor(Color.rgb(32,40,49));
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
                String directory = getFilesDir().getAbsolutePath();
                com.chaquo.python.PyObject updates = null;
                if ("cn.pricepilot.app".equals(getPackageName())) {
                    String version = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
                    updates = python.getModule("backend.android_updates").callAttr("AndroidUpdates",
                            directory, getCacheDir().getAbsolutePath(), version, new UpdateInstaller(this));
                }
                String url = python.getModule("native_host").callAttr("start", directory, html, updates).toString();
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
                if(fileCallback!=null)fileCallback.onReceiveValue(null);
                fileCallback=callback;
                boolean image = false;
                for (String type : params.getAcceptTypes()) {
                    if (type != null && type.startsWith("image/")) image = true;
                }
                if (cameraPhoto != null) CaptureProvider.file(MainActivity.this, cameraPhoto).delete();
                cameraPhoto = null;
                Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE);
                picker.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
                // Some document providers identify JSON exports as plain text or octet-stream.
                // The team-import form checks content and schema after a selection.
                picker.setType(image ? "image/*" : "*/*");
                Intent chooser = Intent.createChooser(picker, image ? "拍摄或选择单据照片" : "选择商品资料");
                if (image) {
                    cameraPhoto = CaptureProvider.newPhoto(MainActivity.this);
                    Intent camera = new Intent(android.provider.MediaStore.ACTION_IMAGE_CAPTURE)
                            .putExtra(android.provider.MediaStore.EXTRA_OUTPUT, cameraPhoto)
                            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
                    camera.setClipData(ClipData.newRawUri("单据照片", cameraPhoto));
                    chooser.putExtra(Intent.EXTRA_INITIAL_INTENTS, new android.os.Parcelable[]{camera});
                }
                try { startActivityForResult(chooser, CHOOSE_FILE); }
                catch(ActivityNotFoundException e) {
                    fileCallback.onReceiveValue(null);
                    fileCallback=null;
                    Toast.makeText(MainActivity.this, "此设备没有可用的文件选择器", Toast.LENGTH_LONG).show();
                }
                return true;
            }
        });
        view.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView w, WebResourceRequest req) {
                Uri target = req.getUrl();
                if (entry.equals(target)) return false;
                if (req.isForMainFrame() && req.hasGesture() && "https".equalsIgnoreCase(target.getScheme())) {
                    try { startActivity(new Intent(Intent.ACTION_VIEW, target).addCategory(Intent.CATEGORY_BROWSABLE)); }
                    catch (ActivityNotFoundException e) { Toast.makeText(MainActivity.this, "此设备没有可打开链接的浏览器", Toast.LENGTH_LONG).show(); }
                }
                return true;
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
        if(fileCallback!=null){fileCallback.onReceiveValue(null);fileCallback=null;}
        if(cameraPhoto!=null)CaptureProvider.file(this,cameraPhoto).delete();
        if (view!=null) {view.stopLoading();view.destroy();}
        if (isFinishing()) worker.execute(() -> {
            if (Python.isStarted()) Python.getInstance().getModule("native_host").callAttr("stop");
        });
        super.onDestroy();
    }
}
