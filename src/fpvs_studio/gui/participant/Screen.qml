import QtQuick

Rectangle {
    id: page
    required property var elements
    required property var form
    required property string limitMessage
    property bool designing: false
    property bool activateOnPress: false
    property bool keyboardNavigation: false
    property string inspected: ""
    property var drag: ({})
    readonly property var answers: form ? form.state : ({})

    function focusNext(index, step) {
        for (let offset = 1; offset <= rows.count; ++offset) {
            const row = rows.itemAt((index + offset * step + rows.count) % rows.count)
            if (row && row.enabled && row.target) {
                row.target.forceActiveFocus(Qt.TabFocusReason)
                return
            }
        }
    }
    function navigate(event, index) {
        if (event.key === Qt.Key_Escape) {
            if (!event.isAutoRepeat) form.cancel()
        } else if (event.key === Qt.Key_Tab || event.key === Qt.Key_Backtab) {
            keyboardNavigation = true
            focusNext(index, event.key === Qt.Key_Backtab || event.modifiers & Qt.ShiftModifier ? -1 : 1)
        } else return
        event.accepted = true
    }
    Component.onCompleted: if (!designing) focusNext(-1, 1)

    Repeater {
        id: rows
        model: page.elements
        delegate: Rectangle {
            id: cell
            required property var modelData
            required property int index
            readonly property var spec: modelData
            readonly property string kind: spec.kind
            readonly property bool entry: kind === "input"
            readonly property bool image: spec.picture.length > 0
            readonly property bool feedback: kind === "feedback"
            readonly property bool picked: kind === "rating" ? page.answers.rating === spec.key
                : kind === "choice" && (page.answers.choices || []).indexOf(spec.key) >= 0
            readonly property Item target: entry && editor.item ? editor.item.field
                                                  : spec.button ? cell : null
            // Avoid suggesting an answer when a new page first takes focus.
            readonly property bool focused: target !== null && target.activeFocus
                && (entry || page.keyboardNavigation)
            readonly property int align: spec.align === "left" ? Text.AlignLeft
                : spec.align === "right" ? Text.AlignRight : Text.AlignHCenter
            readonly property int pad: image && !spec.padding ? 0
                : spec.button || entry ? Math.max(8, spec.padding) : spec.padding
            readonly property int badge: Math.min(22, width / 4, height / 3)
            readonly property int labelInset: !image && (kind === "choice" || kind === "rating")
                ? Math.max(pad, Math.ceil(badge)) : pad
            readonly property int available: height - 2 * pad
            readonly property string fitError: {
                if (image && (picture.status !== Image.Ready || picture.paintedHeight < 12
                               || picture.paintedWidth < 12))
                    return "The picture is missing or too small."
                if (label.text.length && (label.width <= 0 || label.contentWidth > label.width + 0.5
                        || label.contentHeight > available + 0.5 || label.truncated
                        || (label.lineCount > 1 && spec.line_height < 1)))
                    return "Increase the text area or reduce the font size."
                if (entry && (!editor.item || !editor.item.fits))
                    return "Leave enough room below the prompt for editing."
                return ""
            }
            objectName: spec.key
            readonly property var frame: page.drag.key === spec.key ? page.drag : spec
            x: frame.x
            y: frame.y
            z: spec.z
            width: frame.w
            height: frame.h
            color: spec.fill
            radius: spec.radius
            enabled: !!page.answers.open && spec.enabled && (kind !== "submit" || page.answers.ready)
            opacity: enabled || !page.answers.open ? 1 : 0.56
            border.width: picked ? 4 : focused || hit.containsMouse ? 2
                : spec.button && kind !== "submit" && spec.fill !== "transparent" ? 1 : 0
            border.color: picked || focused || hit.containsMouse ? spec.accent
                : Qt.alpha(spec.color, 0.54)
            Accessible.role: spec.button ? Accessible.Button : image ? Accessible.Graphic
                                                                     : Accessible.StaticText
            Accessible.name: feedback ? (page.answers.error || "") : spec.label || spec.alt
            Accessible.checkable: kind === "choice" || kind === "rating"
            Accessible.checked: picked
            Accessible.focusable: !!target
            Accessible.onPressAction: if (!page.designing && spec.button && enabled) page.form.activate(spec.key)

            Keys.onPressed: event => {
                if (page.designing) return
                page.navigate(event, index)
                if (!event.accepted && spec.button && (event.key === Qt.Key_Space
                        || event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) {
                    event.accepted = true
                    page.keyboardNavigation = true
                    if (!event.isAutoRepeat) page.form.activate(spec.key)
                }
            }

            Image {
                id: picture
                visible: cell.image
                x: cell.pad
                y: cell.pad
                width: cell.width - 2 * cell.pad
                height: Math.max(0, cell.available - (cell.spec.label ? label.height + 4 : 0))
                source: cell.image ? "image://pictures/" + cell.spec.picture : ""
                fillMode: Image.PreserveAspectFit
                horizontalAlignment: cell.align
                asynchronous: false
                cache: false
            }
            Text {
                id: label
                x: cell.labelInset
                width: cell.width - 2 * cell.labelInset
                y: cell.entry ? cell.pad : cell.image ? cell.height - cell.pad - height
                                                       : Math.round((cell.height - height) / 2)
                text: cell.feedback ? (page.answers.error || page.limitMessage) : cell.spec.label
                visible: !cell.feedback || !!page.answers.error
                         || (page.designing && page.inspected === cell.spec.key)
                textFormat: Text.PlainText
                font.family: cell.spec.family
                font.pixelSize: cell.spec.size
                font.bold: cell.spec.bold
                lineHeight: cell.spec.line_height
                color: cell.spec.color
                wrapMode: Text.Wrap
                horizontalAlignment: cell.align
            }
            Loader {
                id: editor
                active: cell.entry
                enabled: !page.designing
                x: cell.pad
                y: cell.pad + label.height + Math.round(cell.spec.size * 0.35)
                width: cell.width - 2 * cell.pad
                height: Math.max(0, cell.height - cell.pad - y)
                sourceComponent: Answer {
                    spec: cell.spec
                    alignment: cell.align
                    onEdited: value => {
                        if (page.designing || !page.form) return
                        const accepted = page.form.edit(cell.spec.key, value)
                        if (accepted !== value && field) field.text = accepted
                    }
                    onNavigate: event => page.navigate(event, cell.index)
                }
            }
            Rectangle {
                anchors.fill: parent
                radius: parent.radius
                color: cell.spec.accent
                // Recognition pictures must retain their original colors under the pointer.
                visible: !cell.image
                opacity: hit.pressed ? 0.22 : hit.containsMouse ? 0.09 : 0
            }
            // A second inset edge distinguishes keyboard focus from a saved choice.
            Rectangle {
                visible: cell.focused
                anchors.fill: parent
                anchors.margins: 5
                color: "transparent"
                radius: Math.max(0, parent.radius - 5)
                border.width: 2
                border.color: cell.spec.color
            }
            Rectangle {
                visible: cell.picked
                anchors.right: parent.right
                anchors.top: parent.top
                width: cell.badge
                height: width
                radius: Math.min(cell.radius, width / 2)
                color: cell.spec.accent
                // A check stays visible even when two authored colors look similar.
                Canvas {
                    anchors.fill: parent
                    onPaint: {
                        const pen = getContext("2d")
                        pen.strokeStyle = cell.spec.mark
                        pen.lineWidth = Math.max(2, width * 0.11)
                        pen.beginPath()
                        pen.moveTo(width * 0.22, height * 0.48)
                        pen.lineTo(width * 0.43, height * 0.7)
                        pen.lineTo(width * 0.79, height * 0.28)
                        pen.stroke()
                    }
                }
            }
            MouseArea {
                id: hit
                enabled: !page.designing && cell.spec.button && cell.enabled
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                acceptedButtons: page.activateOnPress
                    ? Qt.LeftButton | Qt.MiddleButton | Qt.RightButton : Qt.LeftButton
                function activate() {
                    page.keyboardNavigation = false
                    cell.forceActiveFocus(Qt.MouseFocusReason)
                    page.form.activate(cell.spec.key)
                }
                onPressed: if (page.activateOnPress) activate()
                onClicked: if (!page.activateOnPress) activate()
            }
        }
    }
}
