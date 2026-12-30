#include <QGuiApplication>
#include <QAction>
#include <QProcess>
#include <QTimer>
#include <QQueue>
#include <QJsonDocument>
#include <QJsonObject>
#include <QDBusInterface>
#include <QDBusReply>
#include <QDBusConnection>
#include <QDebug>
#include <QtEndian>
#include <KGlobalAccel>
#include <KModifierKeyInfo>
#include "keyboard.h"

const QString name = "cohere-dictation";
void tell(const QString &message) {
    QProcess::startDetached(
        "/usr/bin/notify-send",
        {"-a", "Cohere Dictation", "-i", "audio-input-microphone", "Cohere Dictation", message});
}
class Guard : public QObject {
    Q_OBJECT
    Q_CLASSINFO("D-Bus Interface", "local.CohereGuard")
  public:
    bool ready = false, locked = true;
    quint64 epoch = 0;
  public slots:
    void online() {
        ready = true;
        qInfo() << "Window guard ready";
    }
    void invalidate() {
        ++epoch;
        emit changed();
    }
    void lockChanged(bool active) {
        locked = active;
        invalidate();
    }
  signals:
    void changed();
};
#include "main.moc"

int main(int argc, char **argv) try {
    QGuiApplication app(argc, argv);
    app.setQuitOnLastWindowClosed(false);
    app.setApplicationName(name);
    app.setApplicationDisplayName("Cohere Dictation");
    QString dir = app.applicationDirPath();
    QAction action("Hold Right Alt to dictate", &app);
    action.setObjectName("hold");
    auto global = KGlobalAccel::self();
    if (app.arguments().contains("--unregister")) {
        global->setShortcut(&action, {QKeySequence(Qt::Key_Hangul_Hanja)});
        global->removeAllShortcuts(&action);
        return 0;
    }
    Guard guard;
    auto bus = QDBusConnection::sessionBus();
    if (!bus.registerService("local.CohereDictation") ||
        !bus.registerObject("/Guard", &guard, QDBusConnection::ExportAllSlots))
        return 2;
    QDBusInterface screen("org.freedesktop.ScreenSaver", "/ScreenSaver",
                          "org.freedesktop.ScreenSaver");
    bus.connect("org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver",
                "ActiveChanged", &guard, SLOT(lockChanged(bool)));
    QDBusReply<bool> state = screen.call("GetActive");
    if (!state.isValid()) {
        qCritical() << "Cannot check lock screen";
        return 3;
    }
    guard.locked = state.value();
    QDBusInterface scripting("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting");
    scripting.call("unloadScript", name);
    QDBusReply<int> id = scripting.call("loadScript", dir + "/focus.js", name);
    if (!id.isValid() || id.value() < 0) {
        qCritical() << "Cannot load focus guard";
        return 4;
    }
    QDBusInterface script("org.kde.KWin", QString("/Scripting/Script%1").arg(id.value()),
                          "org.kde.kwin.Script");
    script.asyncCall("run");
    QTimer::singleShot(5000, &app, [&] {
        if (!guard.ready) {
            qCritical() << "Focus guard offline";
            app.exit(5);
        }
    });

    // Keep the keyboard and the model worker alive between holds. Only the
    // recorder runs on demand. Each job belongs to one uninterrupted focus epoch.
    Keyboard keys;
    KModifierKeyInfo mods;
    QProcess worker, mic;
    worker.setProcessChannelMode(QProcess::ForwardedErrorChannel);
    mic.setProcessChannelMode(QProcess::ForwardedErrorChannel);
    bool warm = false, held = false;
    quint64 origin = 0;
    QByteArray audio;
    QQueue<quint64> jobs;
    QString pending;
    QTimer typing;
    typing.setTimerType(Qt::PreciseTimer);
    typing.setInterval(3);
    QTimer limit;
    limit.setSingleShot(true);
    auto cancel = [&] {
        held = false;
        if (mic.state() != QProcess::NotRunning)
            mic.kill();
        audio.clear();
        limit.stop();
        typing.stop();
        pending.clear();
    };
    QObject::connect(&guard, &Guard::changed, &app, cancel);
    QObject::connect(&typing, &QTimer::timeout, &app, [&] {
        if (pending.isEmpty() || guard.locked) {
            typing.stop();
            return;
        }
        for (auto k : {Qt::Key_Control, Qt::Key_Alt, Qt::Key_Meta, Qt::Key_AltGr}) {
            if (mods.isKeyPressed(k)) {
                pending.clear();
                typing.stop();
                tell("Typing canceled while a modifier was held.");
                return;
            }
        }
        if (mods.isKeyPressed(Qt::Key_Shift))
            return;
        if (!keys.type(pending.front().toLatin1(), mods.isKeyLocked(Qt::Key_CapsLock))) {
            pending.clear();
            typing.stop();
            tell("Unable to type into this window.");
            return;
        }
        pending.remove(0, 1);
    });
    // Responses arrive in FIFO order. Discard results after a focus or lock change.
    QObject::connect(&worker, &QProcess::readyReadStandardOutput, &app, [&] {
        while (worker.canReadLine()) {
            QByteArray line = worker.readLine().trimmed();
            if (line == "ready") {
                warm = true;
                qInfo() << "Cohere Transcribe 2 ready";
                continue;
            }
            if (jobs.isEmpty())
                continue;
            if (jobs.dequeue() != guard.epoch || guard.locked)
                continue;
            auto obj = QJsonDocument::fromJson(line).object();
            if (!obj.contains("text")) {
                tell("Transcription failed. Please try again.");
                continue;
            }
            QString text = obj.value("text").toString().simplified();
            if (text.isEmpty()) {
                tell("No speech detected. Check the selected microphone.");
                continue;
            }
            text.replace(QChar(0x2018), "'")
                .replace(QChar(0x2019), "'")
                .replace(QChar(0x201c), "\"")
                .replace(QChar(0x201d), "\"")
                .replace(QChar(0x2013), "-")
                .replace(QChar(0x2014), "-")
                .replace(QChar(0x2026), "...")
                .replace(QChar(0x20ac), "EUR")
                .replace(QChar(0xa3), "GBP")
                .replace(QChar(0xb0), " degrees");
            for (auto c : text.normalized(QString::NormalizationForm_D)) {
                if (c.category() == QChar::Mark_NonSpacing)
                    continue;
                pending += c.unicode() >= 32 && c.unicode() <= 126 ? c : QChar('?');
            }
            if (!typing.isActive())
                typing.start();
        }
    });
    QObject::connect(&worker, &QProcess::finished, &app, [&] {
        qCritical() << "Recognizer exited";
        cancel();
        app.exit(6);
    });
    QObject::connect(&mic, &QProcess::readyReadStandardOutput, &app, [&] {
        auto chunk = mic.readAllStandardOutput();
        if (held || !audio.isEmpty())
            audio += chunk;
    });
    QObject::connect(&mic, &QProcess::finished, &app, [&] {
        if (held) {
            cancel();
            tell("Recording stopped. Check the selected microphone.");
        }
    });
    auto finish = [&] {
        held = false;
        limit.stop();
        mic.kill();
        mic.waitForFinished(200);
        audio += mic.readAllStandardOutput();
        if (origin == guard.epoch && !guard.locked && audio.size() >= 6400) {
            if (!warm)
                tell("Loading Cohere Transcribe 2…");
            jobs.enqueue(origin);
            quint32 n = qToLittleEndian(quint32(audio.size()));
            worker.write(reinterpret_cast<char *>(&n), sizeof(n));
            worker.write(audio);
        }
        audio.clear();
    };
    // Bound capture if a keyboard disconnects and KDE never receives key-up.
    QObject::connect(&limit, &QTimer::timeout, &app, [&] {
        if (held) {
            finish();
            tell("Recording stopped after 15 minutes. Release Right Alt to start another "
                 "dictation.");
        }
    });
    QObject::connect(
        global, &KGlobalAccel::globalShortcutActiveChanged, &app, [&](QAction *a, bool down) {
            if (a != &action)
                return;
            if (down) {
                if (held || guard.locked || !guard.ready)
                    return;
                if (mic.state() != QProcess::NotRunning)
                    mic.waitForFinished(200);
                audio.clear();
                origin = guard.epoch;
                held = true;
                mic.start("/usr/bin/parec",
                          {"--device=" + qEnvironmentVariable("COHERE_SOURCE", "@DEFAULT_SOURCE@"),
                           "--raw", "--format=s16le", "--channels=1", "--rate=16000",
                           "--latency-msec=12", "--process-time-msec=6",
                           "--client-name=Cohere Dictation", "--stream-name=Right Alt dictation"},
                          QIODevice::ReadOnly);
                limit.start(900000);
                if (!mic.waitForStarted(500)) {
                    cancel();
                    tell("Could not start the microphone.");
                }
            } else if (held)
                finish();
        });
    // The installer maps Right Alt alone to this otherwise unused keysym.
    if (!KGlobalAccel::setGlobalShortcut(&action, QKeySequence(Qt::Key_Hangul_Hanja)) ||
        !global->shortcut(&action).contains(QKeySequence(Qt::Key_Hangul_Hanja))) {
        qCritical() << "Cannot register Right Alt shortcut";
        return 7;
    }
    worker.start(dir + "/venv/bin/python", {"-IB", dir + "/recognize.py"});
    if (!worker.waitForStarted(1000))
        return 8;
    qInfo() << "Shortcut ready. Modifier detection:" << mods.knowsKey(Qt::Key_Control);
    return app.exec();
} catch (const std::exception &e) {
    qCritical() << e.what();
    return 9;
}
