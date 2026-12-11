plugins {
    id("com.android.library")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.humanblackbox.testing"
    compileSdk = 34
    defaultConfig {
        minSdk = 29
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        // Unmeasured defaults: the operator must override these with
        // -e stage1_p95_budget_ms=... / -e delegate_fallback_budget=...
        // (or replace the sentinel in their own BuildConfig variant).
        buildConfigField("String", "STAGE1_P95_BUDGET_MS", "\"[INSERT MEASURED VALUE]\"")
        buildConfigField("String", "DELEGATE_FALLBACK_RATE_BUDGET", "\"[INSERT MEASURED VALUE]\"")
    }
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation(project(":core"))
    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
}
