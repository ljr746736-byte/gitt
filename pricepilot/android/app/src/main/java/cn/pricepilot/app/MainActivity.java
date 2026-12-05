package cn.pricepilot.app;

import android.app.Activity;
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
        if (view!=null) {view.stopLoading();view.destroy();}
        if (isFinishing()) worker.execute(() -> {
            if (Python.isStarted()) Python.getInstance().getModule("native_host").callAttr("stop");
        });
        super.onDestroy();
    }
}
