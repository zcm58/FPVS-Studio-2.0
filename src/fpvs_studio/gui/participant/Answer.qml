import QtQuick

Item {
    id: answer
    required property var spec
    required property int alignment
    readonly property Item field: loader.item ? loader.item.control : null
    readonly property bool fits: width >= spec.size * 2 && height >= metrics.height + 3
    signal edited(string value)
    signal navigate(var event)

    FontMetrics {
        id: metrics
        font.family: answer.spec.family
        font.pixelSize: answer.spec.size
        font.bold: answer.spec.bold
    }
    Loader {
        id: loader
        anchors.fill: parent
        sourceComponent: answer.spec.multiline ? paragraph : line
    }
    Component {
        id: line
        TextInput {
            readonly property Item control: this
            objectName: "input_" + answer.spec.key
            Accessible.name: answer.spec.label
            clip: true
            font: metrics.font
            color: answer.spec.color
            selectionColor: answer.spec.accent
            selectedTextColor: answer.spec.mark
            horizontalAlignment: answer.alignment
            verticalAlignment: TextInput.AlignVCenter
            selectByMouse: true
            onTextChanged: answer.edited(text)
            Keys.onPressed: event => answer.navigate(event)
        }
    }
    Component {
        id: paragraph
        Flickable {
            id: scroll
            readonly property Item control: paragraphText
            clip: true
            contentHeight: paragraphText.height
            contentWidth: width
            boundsBehavior: Flickable.StopAtBounds
            TextEdit {
                id: paragraphText
                objectName: "input_" + answer.spec.key
                Accessible.name: answer.spec.label
                width: scroll.width
                height: Math.max(scroll.height, contentHeight)
                textFormat: TextEdit.PlainText
                font: metrics.font
                color: answer.spec.color
                selectionColor: answer.spec.accent
                selectedTextColor: answer.spec.mark
                horizontalAlignment: answer.alignment
                wrapMode: TextEdit.Wrap
                selectByMouse: true
                onTextChanged: answer.edited(text)
                Keys.onPressed: event => answer.navigate(event)
                onCursorRectangleChanged: {
                    const r = cursorRectangle
                    if (r.y < scroll.contentY) scroll.contentY = r.y
                    else if (r.y + r.height > scroll.contentY + scroll.height)
                        scroll.contentY = r.y + r.height - scroll.height
                }
            }
        }
    }
}
