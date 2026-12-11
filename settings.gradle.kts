pluginManagement {
    repositories {
        // Keep these repositories unfiltered. Repository content filters are an
        // optional resolution optimisation, and the previous allowlist called a
        // Gradle API that does not exist (includeGroupBy) while also excluding
        // groups this build resolves from Google (for example androidx.*).
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(org.gradle.api.initialization.resolve.RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        // See the note in pluginManagement: no content allowlist is used.
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

// Plugin versions are declared once in the root build.gradle.kts. Declaring
// them here as well would put them on the settings classpath twice.
include(
    ":core",
    ":sensors",
    ":ml-audio",
    ":ml-motion",
    ":ml-vision",
    ":ml-fusion",
    ":localruntime",
    ":data",
    ":cloud",
    ":testing",
    ":scripts",
    ":app",
)