package org.zfxx.member;

/** Older Android versions have no per-process WebView directory API. The isolated origin
 * and disabled cookies keep the local sandbox separate within the single provider process. */
public final class LegacyTrialActivity extends TrialActivity {}
