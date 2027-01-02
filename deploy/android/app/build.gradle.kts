import java.util.Properties

plugins { id("com.android.application") }

// The release key stays outside the repo, mounted at /keys in the build container.
val keyProps = Properties().apply {
    val f = file("/keys/keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "xyz.hihilabs.own"
    compileSdk = 35
    buildToolsVersion = "35.0.0"
    defaultConfig {
        applicationId = "xyz.hihilabs.own"      // its own app: sits beside the hihilabs.xyz one
        minSdk = 26
        targetSdk = 34                          // 35 would draw the page under the status bar
        versionCode = 27
        versionName = "0.27"
    }
    signingConfigs {
        create("release") {
            if (keyProps.isNotEmpty()) {
                storeFile = file(keyProps.getProperty("storeFile"))
                storePassword = keyProps.getProperty("storePassword")
                keyAlias = keyProps.getProperty("keyAlias")
                keyPassword = keyProps.getProperty("keyPassword")
            }
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            if (keyProps.isNotEmpty()) signingConfig = signingConfigs.getByName("release")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("com.google.crypto.tink:tink-android:1.16.0")    // HPKE, Ed25519, X25519
}
