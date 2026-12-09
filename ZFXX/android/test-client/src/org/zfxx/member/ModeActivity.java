package org.zfxx.member;

import android.app.Activity;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.io.IOException;
import java.io.InputStream;

public final class ModeActivity extends Activity {
    private static final int GREEN = Color.rgb(66, 91, 44);
    private static final int INK = Color.rgb(32, 35, 28);
    private static final int PAPER = Color.rgb(252, 252, 249);

    private int dp(int units) { return Math.round(units * getResources().getDisplayMetrics().density); }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        getWindow().setStatusBarColor(PAPER);
        getWindow().setNavigationBarColor(PAPER);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(PAPER);
        frame.setFitsSystemWindows(true);
        setContentView(frame);
        boolean wide = getResources().getConfiguration().orientation == Configuration.ORIENTATION_LANDSCAPE;
        ImageView silk = art(wide ? "silk-wide.webp" : "silk.webp");
        silk.setScaleType(ImageView.ScaleType.CENTER_CROP);
        silk.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        frame.addView(silk, new FrameLayout.LayoutParams(-1, -1));

        ScrollView page = new ScrollView(this);
        page.setFillViewport(true);
        frame.addView(page);
        LinearLayout content = new LinearLayout(this);
        content.setGravity(Gravity.TOP | Gravity.CENTER_HORIZONTAL);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(23), dp(34), dp(23), dp(40));
        page.addView(content);
        LinearLayout brand = new LinearLayout(this);
        brand.setGravity(Gravity.CENTER_VERTICAL);
        content.addView(brand, new LinearLayout.LayoutParams(-1, -2));
        ImageView logo = art("wordmark.png");
        logo.setContentDescription("ZFXX");
        logo.setScaleType(ImageView.ScaleType.FIT_CENTER);
        GradientDrawable mark = new GradientDrawable();
        mark.setColor(Color.rgb(45, 77, 51));
        mark.setCornerRadius(dp(7));
        logo.setBackground(mark);
        logo.setColorFilter(Color.WHITE);
        logo.setPadding(dp(7), dp(5), dp(7), dp(5));
        brand.addView(logo, new LinearLayout.LayoutParams(dp(80), dp(29)));
        TextView brandName = text("浙服新享", 18, INK);
        brandName.setPadding(dp(10), 0, 0, 0);
        brandName.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        brand.addView(brandName);
        TextView association = text("浙江省服装行业协会 · 知识共享平台", 13, Color.rgb(105, 109, 97));
        association.setPadding(0, dp(9), 0, 0);
        content.addView(association, new LinearLayout.LayoutParams(-1, -2));
        TextView heading = text("选择体验方式", 27, INK);
        heading.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        heading.setPadding(0, dp(47), 0, dp(18));
        content.addView(heading, new LinearLayout.LayoutParams(-1, -2));
        Class<?> offline = Build.VERSION.SDK_INT >= 28 ? TrialActivity.class : LegacyTrialActivity.class;
        Button preview = new Button(this, null, android.R.attr.borderlessButtonStyle);
        preview.setText("免费读完整示例");
        preview.setTextColor(GREEN);
        preview.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        preview.setOnClickListener(v -> startActivity(new Intent(this, offline).putExtra("example", true)));
        option(content, "本机试用", "无需手机验证，虚构内容保存在这台设备。", true,
                offline);
        option(content, "连接测试服务器", "通过 USB 使用电脑测试收件箱与会员服务。", false, TestOnlineActivity.class);
        content.addView(preview, new LinearLayout.LayoutParams(-1, -2));
    }

    private ImageView art(String name) {
        ImageView view = new ImageView(this);
        try (InputStream input = getAssets().open(name)) {
            view.setImageBitmap(BitmapFactory.decodeStream(input));
        } catch (IOException missing) {
            throw new IllegalStateException("Missing bundled artwork: " + name, missing);
        }
        return view;
    }

    private TextView text(String value, int size, int color) {
        TextView label = new TextView(this);
        label.setText(value);
        label.setTextSize(size);
        label.setTextColor(color);
        label.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        return label;
    }

    private void option(LinearLayout parent, String title, String detail, boolean primary, Class<?> activity) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(16), dp(10), dp(16), dp(14));
        GradientDrawable surface = new GradientDrawable();
        surface.setColor(primary ? Color.rgb(52, 83, 56) : Color.argb(226, 255, 255, 248));
        surface.setCornerRadius(dp(15));
        surface.setStroke(dp(1), primary ? Color.rgb(198, 218, 175) : Color.rgb(222, 228, 214));
        card.setBackground(surface);
        LinearLayout.LayoutParams row = new LinearLayout.LayoutParams(-1, -2);
        row.bottomMargin = dp(12);
        parent.addView(card, row);
        LinearLayout line = new LinearLayout(this);
        line.setGravity(Gravity.CENTER_VERTICAL);
        card.addView(line, new LinearLayout.LayoutParams(-1, -2));
        Button choose = new Button(this, null, android.R.attr.borderlessButtonStyle);
        choose.setPadding(0,0,0,0);
        choose.setAllCaps(false);
        choose.setText(title);
        choose.setTextSize(19);
        choose.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        choose.setTextColor(primary ? Color.WHITE : INK);
        choose.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        choose.setBackground(new RippleDrawable(ColorStateList.valueOf(0x18659246), null, null));
        choose.setMinHeight(dp(44));
        View.OnClickListener enter = v -> startActivity(new Intent(this, activity));
        choose.setOnClickListener(enter);
        card.setOnClickListener(enter);
        line.addView(choose, new LinearLayout.LayoutParams(0, -2, 1));
        TextView arrow = text("→", 23, GREEN);
        arrow.setGravity(Gravity.CENTER);
        arrow.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        GradientDrawable circle = new GradientDrawable();
        circle.setShape(GradientDrawable.OVAL);
        circle.setColor(primary ? Color.rgb(184, 220, 141) : Color.rgb(238, 244, 229));
        arrow.setBackground(circle);
        line.addView(arrow, new LinearLayout.LayoutParams(dp(31), dp(31)));
        TextView hint = text(detail, 14, primary ? Color.rgb(231, 240, 226) : Color.rgb(77, 87, 71));
        card.addView(hint);
    }
}
