plugins {
    alias(libs.plugins.kotlin.jvm)
}
kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }
java { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
dependencies {
    api(project(":core"))
    api(libs.jaudiotagger)
    testImplementation(libs.kotlin.test)
}
tasks.test { useJUnitPlatform(); testLogging { events("failed", "skipped"); showStandardStreams = false } }
