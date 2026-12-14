import QtQuick

Item {
    id: root
    width: 960
    height: 600
    property int page: 0
    property int bits: 0
    property int count: 0
    property bool preparing: true
    property var cards: []
    property var study: []
    property string face: "Open Sans"
    signal action(string token)

    readonly property real unit: Math.min(width / 960, height / 600)
    readonly property color ink: "#f3f7f6"
    readonly property color mint: "#80e1c6"
    property color night: "#122333"
    property bool covered: false
    readonly property color muted: "#c2d3df"
    focus: true
    Keys.onPressed: event => {
        if (event.isAutoRepeat) return
        if (event.key === Qt.Key_Escape) action("abort")
        else if (preparing || covered) return
        else if (event.key === Qt.Key_Space) action("space")
        else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) action("return")
        else if (event.key >= Qt.Key_1 && event.key <= Qt.Key_8)
            action(String(event.key - Qt.Key_0))
        else return
        event.accepted = true
    }

    component Label: Text {
        font.family: root.face
        color: root.ink
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        textFormat: Text.PlainText
        renderType: Text.QtRendering
    }

    Rectangle {
        id: sheet
        objectName: "sheet"
        anchors.fill: parent
        color: root.night
        property bool intro: root.page === 0
        property bool recall: root.page === 2
        property bool survey: root.page === 3
        property bool done: root.page === 4
        property bool centered: intro || done
        Label {
            id: title
            anchors.horizontalCenter: parent.horizontalCenter
            y: (sheet.centered ? 159 : sheet.survey ? 161 : 26) * root.unit
            font.pixelSize: (sheet.centered ? 44 : 32) * root.unit
            font.weight: Font.DemiBold
            text: ["Picture memory", "Remember these four pictures",
                   "Choose the four pictures you saw", "How confident are you in your choices?",
                   "Thank you"][root.page]
        }
        Label {
            id: hint
            anchors.horizontalCenter: parent.horizontalCenter
            y: title.y + title.height + (sheet.centered ? 18 : 6) * root.unit
            font.pixelSize: (sheet.centered ? 22 : 18) * root.unit
            color: root.muted
            lineHeight: 1.26
            text: ["Study four pictures, then watch a short sequence of patterns.\nAfterward, pick the pictures you remember.",
                   "Take as long as you need. Press Space to start the sequence.",
                   "Click a picture or press its number to select or deselect it.",
                   "Select a rating or press a number from 1 to 5.",
                   "You have completed the task."][root.page]
        }
        Grid {
            id: choices
            columns: sheet.recall ? 4 : 2
            spacing: 16 * root.unit
            anchors.horizontalCenter: parent.horizontalCenter
            y: 136 * root.unit
            visible: root.page === 1 || sheet.recall
            Repeater {
                model: choices.visible ? (sheet.recall ? root.cards : root.study) : []
                Rectangle {
                    required property string modelData
                    required property int index
                    objectName: "card" + index
                    width: Math.round(164 * root.unit)
                    height: width
                    radius: 12 * root.unit
                    property bool picked: sheet.recall && (root.bits & (1 << index)) !== 0
                    color: picked ? root.mint : "#faf7ef"
                    Rectangle {
                        anchors.fill: parent
                        anchors.margins: 6 * root.unit
                        radius: 8 * root.unit
                        color: "#faf7ef"
                        Image {
                            anchors.centerIn: parent
                            width: 133 * root.unit
                            height: width
                            source: parent.parent.modelData
                            asynchronous: false
                            onStatusChanged: if (status === Image.Error) root.action("error")
                        }
                    }
                    Rectangle {
                        visible: sheet.recall
                        x: 9 * root.unit
                        y: x
                        width: 27 * root.unit
                        height: width
                        radius: width / 2
                        color: parent.picked ? root.night : "#e3e6e1"
                        Label {
                            anchors.fill: parent
                            text: parent.parent.index + 1
                            font.pixelSize: 16 * root.unit
                            color: parent.parent.picked ? root.mint : root.night
                        }
                    }
                    MouseArea {
                        anchors.fill: parent
                        enabled: sheet.recall
                        onPressed: root.action(String(parent.index + 1))
                    }
                }
            }
        }
        Row {
            id: scaleRow
            anchors.horizontalCenter: parent.horizontalCenter
            y: 286 * root.unit
            spacing: 14 * root.unit
            visible: sheet.survey
            Repeater {
                model: 5
                Rectangle {
                    required property int index
                    objectName: "score" + index
                    width: 98 * root.unit
                    height: 82 * root.unit
                    radius: 12 * root.unit
                    color: "#233e51"
                    border.color: "#80afbc"
                    Label {
                        anchors.centerIn: parent
                        text: parent.index + 1
                        font.pixelSize: 30 * root.unit
                    }
                    MouseArea {
                        anchors.fill: parent
                        onPressed: root.action(String(parent.index + 1))
                    }
                }
            }
        }
        Label {
            anchors.left: scaleRow.left
            y: 385 * root.unit
            visible: sheet.survey
            text: "Not at all confident"
            font.pixelSize: 18 * root.unit
            color: root.muted
        }
        Label {
            anchors.right: scaleRow.right
            y: 385 * root.unit
            visible: sheet.survey
            text: "Very confident"
            font.pixelSize: 18 * root.unit
            color: root.muted
        }
        Label {
            objectName: "exitHint"
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.margins: 22 * root.unit
            font.pixelSize: 16 * root.unit
            color: root.muted
            text: "Esc to exit"
        }
        Rectangle {
            id: next
            objectName: "next"
            visible: !sheet.survey
            anchors.horizontalCenter: parent.horizontalCenter
            y: (sheet.centered ? 352 : 520) * root.unit
            width: 278 * root.unit
            height: 54 * root.unit
            radius: 10 * root.unit
            enabled: !sheet.recall || root.count === 4
            color: enabled ? root.mint : "#2b4354"
            Label {
                anchors.centerIn: parent
                font.pixelSize: 19 * root.unit
                font.weight: Font.DemiBold
                color: next.enabled ? root.night : root.muted
                text: ["Begin  ·  Space", "Start  ·  Space",
                       next.enabled ? "Submit  ·  Enter" : "Select four pictures",
                       "", "Finish  ·  Enter"][root.page]
            }
            MouseArea {
                anchors.fill: parent
                onPressed: root.action(sheet.recall || sheet.done ? "return" : "space")
            }
        }
    }
    Rectangle {
        anchors.fill: parent
        color: root.covered ? "#303c46" : root.night
        visible: root.preparing || root.covered
        Label {
            visible: !root.covered
            anchors.centerIn: parent
            font.pixelSize: 22 * root.unit
            text: "Preparing pictures…"
        }
        MouseArea { anchors.fill: parent }
    }
}
