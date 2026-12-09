package org.zfxx.member;

import android.app.Application;
import android.os.Build;
import android.webkit.WebView;

public final class TestApplication extends Application {
    @Override public void onCreate() {
        super.onCreate();
        if (Build.VERSION.SDK_INT >= 28 && getProcessName().endsWith(":trial")) {
            WebView.setDataDirectorySuffix("local_trial");
        }
    }
}
