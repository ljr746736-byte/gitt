package cn.pricepilot.app;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import com.google.android.gms.tasks.Tasks;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.TextRecognition;
import com.google.mlkit.vision.text.TextRecognizer;
import com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions;
import java.util.concurrent.TimeUnit;

/** Called on the Python HTTP worker with a normalized, bounded JPEG. */
public final class LabelOcr {
    private LabelOcr() {}

    public static String read(byte[] jpeg) throws Exception {
        Bitmap bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length);
        if (bitmap == null) throw new IllegalArgumentException("图片读取失败");
        TextRecognizer reader = TextRecognition.getClient(new ChineseTextRecognizerOptions.Builder().build());
        try {
            return Tasks.await(reader.process(InputImage.fromBitmap(bitmap, 0)), 18, TimeUnit.SECONDS).getText();
        } finally {
            reader.close();
        }
    }
}
