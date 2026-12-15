import QtQuick

Rectangle {
    id: page
    required property string family
    required property color foreground
    required property color muted
    required property color accent
    required property string heading
    required property string body
    required property string prompt
    required property string footer
    property real scaleFactor: 1
    readonly property real em: Math.min(1.5, Math.max(0.85, height / 720)) * scaleFactor
    readonly property bool fits: content.height <= height * 0.90

    Column {
        id: content
        anchors.centerIn: parent
        width: Math.min(parent.width * 0.86, 1080)
        spacing: Math.round(24 * em)

        Text {
            width: parent.width
            text: heading
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            font.family: page.family
            font.bold: true
            font.pixelSize: Math.round(36 * em)
            color: page.foreground
        }
        Text {
            visible: text.length > 0
            width: parent.width
            text: body
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            font.family: page.family
            font.pixelSize: Math.round(25 * em)
            lineHeight: 1.15
            color: page.foreground
        }
        Text {
            visible: text.length > 0
            width: parent.width
            text: prompt
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            font.family: page.family
            font.bold: true
            font.pixelSize: Math.round(22 * em)
            color: page.accent
        }
        Text {
            visible: text.length > 0
            width: parent.width
            text: footer
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            font.family: page.family
            font.pixelSize: Math.max(14, Math.round(17 * em))
            color: page.muted
        }
    }
}
