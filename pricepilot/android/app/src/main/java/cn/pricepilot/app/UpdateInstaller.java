package cn.pricepilot.app;

import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import androidx.core.content.FileProvider;
import java.io.File;

public final class UpdateInstaller {
    private final Context context;

    public UpdateInstaller(Context context) {
        this.context = context.getApplicationContext();
    }

    public String openInstaller(String version) {
        File apk = new File(context.getCacheDir(), "pricepilot-apks/PricePilot.apk");
        PackageManager manager = context.getPackageManager();
        PackageInfo candidate = manager.getPackageArchiveInfo(apk.getAbsolutePath(), 0);
        if (candidate == null || !context.getPackageName().equals(candidate.packageName)
                || !version.equals(candidate.versionName)) {
            return "更新包与当前应用不匹配，请重新检查更新。";
        }
        try {
            if (Build.VERSION.SDK_INT >= 26 && !manager.canRequestPackageInstalls()) {
                Intent settings = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + context.getPackageName()));
                context.startActivity(settings.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                return "请允许定价AI安装更新，返回后点“继续安装”。";
            }
            Uri uri = FileProvider.getUriForFile(context, context.getPackageName() + ".updates", apk);
            Intent installer = new Intent(Intent.ACTION_VIEW)
                    .setDataAndType(uri, "application/vnd.android.package-archive")
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
            installer.setClipData(ClipData.newRawUri("定价AI", uri));
            context.startActivity(installer);
            return "请在安卓系统弹窗中确认更新。";
        } catch (android.content.ActivityNotFoundException | SecurityException e) {
            return "系统未能打开安装确认，请检查此设备的应用安装权限。";
        }
    }
}
