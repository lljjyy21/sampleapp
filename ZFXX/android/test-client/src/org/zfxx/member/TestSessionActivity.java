package org.zfxx.member;

import android.graphics.Color;
import android.graphics.Typeface;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.os.Build;

public abstract class TestSessionActivity extends MainActivity {
    protected abstract String modeName();

    @Override public void setContentView(View content) {
        int paper = Color.rgb(252, 252, 249);
        getWindow().setStatusBarColor(paper);
        getWindow().setNavigationBarColor(paper);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        LinearLayout frame = new LinearLayout(this);
        frame.setOrientation(LinearLayout.VERTICAL);
        frame.setBackgroundColor(paper);
        if (Build.VERSION.SDK_INT >= 35) {
            content.setOnApplyWindowInsetsListener(null);
            frame.setOnApplyWindowInsetsListener((v, insets) -> {
                android.graphics.Insets bars = insets.getInsets(android.view.WindowInsets.Type.systemBars()
                        | android.view.WindowInsets.Type.displayCutout() | android.view.WindowInsets.Type.ime());
                frame.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return insets;
            });
        }
        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        float density = getResources().getDisplayMetrics().density;
        int pad = Math.round(density * 12);
        bar.setPadding(pad, 0, pad / 2, 0);
        TextView mode = new TextView(this);
        mode.setText(modeName());
        mode.setTextColor(Color.rgb(35, 75, 44));
        mode.setTextSize(12);
        mode.setTypeface(Typeface.DEFAULT, Typeface.NORMAL);
        bar.addView(mode, new LinearLayout.LayoutParams(0, -2, 1));
        Button back = new Button(this, null, android.R.attr.borderlessButtonStyle);
        back.setText("切换模式");
        back.setTextColor(Color.rgb(35, 75, 44));
        back.setOnClickListener(v -> finish());
        bar.addView(back, new LinearLayout.LayoutParams(-2, -1));
        frame.addView(bar, new LinearLayout.LayoutParams(-1, Math.round(35 * density)));
        frame.addView(content, new LinearLayout.LayoutParams(-1, 0, 1));
        super.setContentView(frame);
    }
}
