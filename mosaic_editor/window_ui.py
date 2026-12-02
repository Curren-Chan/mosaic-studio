"""
メインウィンドウの画面構築 (Window UI Module)
サイドパネル・画像一覧パネル・アクション・メニュー・ツールバーの生成をまとめます。
ウィジェットは MainWindow の属性として保持します。
"""

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QToolBar,
    QStatusBar,
    QLabel,
    QSlider,
    QSpinBox,
    QPushButton,
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QRadioButton,
    QGroupBox,
    QFrame,
    QListWidget,
    QSizePolicy,
)

from mosaic_editor.auto_detect import DEFAULT_MIN_SCORE, LABEL_GROUPS
from mosaic_editor.canvas import EditorCanvas
from mosaic_editor.orient import ORIENT_EDGES, ORIENT_GRABCUT, ORIENT_NONE, ORIENT_REDETECT
from mosaic_editor.theme import ThemeMode


class WindowUiMixin:
    """MainWindow の画面構築（ウィジェット・アクションの生成と配置）"""

    def _init_ui(self):
        """中央ウィジェットおよびレイアウトの構築"""
        # メインコンテナ
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # サイドコントロールパネル（左側）
        self.side_panel = self._create_side_panel()
        main_layout.addWidget(self.side_panel)

        # フォルダ内の画像一覧（フォルダを開いたときのみ表示）
        self.file_list_panel = self._create_file_list_panel()
        main_layout.addWidget(self.file_list_panel)

        # キャンバスビュー（右側メイン）
        self.canvas = EditorCanvas(self)
        self.canvas.image_modified.connect(self._on_image_modified)
        self.canvas.zoom_changed.connect(self._on_zoom_changed)
        self.canvas.cursor_position_changed.connect(self._on_cursor_moved)
        self.canvas.file_dropped.connect(self.open_path)
        self.canvas.folder_dropped.connect(self.open_path)
        self.canvas.candidates_changed.connect(self._on_candidates_changed)
        self.canvas.selected_candidate_changed.connect(self._refresh_candidate_editors)
        self.canvas.edit_rejected.connect(self._on_edit_rejected)
        main_layout.addWidget(self.canvas, 1)
        self._on_tool_changed()  # 起動時の選択ツール（ブラシ）をキャンバスへ反映

        # ステータスバー
        self.status_bar = QStatusBar(self)
        self.setStatusBar(self.status_bar)

        self.lbl_status_msg = QLabel("画像を読み込んでください（ドラッグ＆ドロップまたは [ファイル] -> [開く]）")
        self.lbl_image_info = QLabel("解像度: - x -")
        self.lbl_cursor_pos = QLabel("座標: X: -, Y: -")
        self.lbl_zoom = QLabel("ズーム: 100%")

        # 長いメッセージ（保存先のフルパス等）でウィンドウの最小幅が広がらないよう、幅は文字列に追従させない
        self.lbl_status_msg.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_bar.addWidget(self.lbl_status_msg, 1)
        self.status_bar.addPermanentWidget(self.lbl_cursor_pos)
        self.status_bar.addPermanentWidget(self.lbl_image_info)
        self.status_bar.addPermanentWidget(self.lbl_zoom)

    def _create_file_list_panel(self) -> QWidget:
        """フォルダ内画像の一覧パネルを作成（フォルダ読込時のみ表示）"""
        panel = QFrame()
        panel.setObjectName("file_list_panel")
        panel.setFixedWidth(220)
        panel.setFrameShape(QFrame.Shape.StyledPanel)

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 12, 10, 12)
        layout.setSpacing(8)

        self.lbl_folder = QLabel()
        self.lbl_folder.setWordWrap(True)
        self.lbl_folder.setStyleSheet("font-weight: bold;")
        layout.addWidget(self.lbl_folder)

        self.file_list = QListWidget()
        self.file_list.setUniformItemSizes(True)
        self.file_list.currentItemChanged.connect(self._on_file_list_current_changed)
        layout.addWidget(self.file_list, 1)

        panel.hide()
        return panel

    def _create_side_panel(self) -> QWidget:
        """ツール・パラメータ調整用のサイドパネルを作成"""
        panel = QFrame()
        panel.setObjectName("side_panel")
        panel.setFixedWidth(260)
        panel.setFrameShape(QFrame.Shape.StyledPanel)

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(14)

        # 0. テーマ設定グループ
        theme_group = QGroupBox("外観テーマ")
        theme_layout = QHBoxLayout(theme_group)
        self.radio_theme_dark = QRadioButton("🌙 ダーク")
        self.radio_theme_light = QRadioButton("☀️ ライト")
        if self.theme_mode == ThemeMode.LIGHT:
            self.radio_theme_light.setChecked(True)
        else:
            self.radio_theme_dark.setChecked(True)

        self.btn_group_theme = QButtonGroup(self)
        self.btn_group_theme.addButton(self.radio_theme_dark)
        self.btn_group_theme.addButton(self.radio_theme_light)
        self.radio_theme_dark.toggled.connect(self._on_theme_radio_changed)
        self.radio_theme_light.toggled.connect(self._on_theme_radio_changed)

        theme_layout.addWidget(self.radio_theme_dark)
        theme_layout.addWidget(self.radio_theme_light)
        layout.addWidget(theme_group)

        # 1. ツール選択グループ
        tool_group = QGroupBox("選択ツール")
        tool_layout = QVBoxLayout(tool_group)
        self.radio_rect = QRadioButton("矩形選択 (長方形で囲む)")
        self.radio_brush = QRadioButton("ブラシ選択 (なぞった部分)")
        self.radio_brush.setChecked(True)

        self.btn_group_tool = QButtonGroup(self)
        self.btn_group_tool.addButton(self.radio_rect)
        self.btn_group_tool.addButton(self.radio_brush)
        self.radio_rect.toggled.connect(self._on_tool_changed)
        self.radio_brush.toggled.connect(self._on_tool_changed)

        tool_layout.addWidget(self.radio_brush)
        tool_layout.addWidget(self.radio_rect)
        layout.addWidget(tool_group)

        # 2. 効果選択グループ
        effect_group = QGroupBox("適用効果")
        effect_layout = QVBoxLayout(effect_group)
        self.radio_pixelate = QRadioButton("ピクセルモザイク (角型)")
        self.radio_blur = QRadioButton("ガウスぼかし (スムース)")
        self.radio_pixelate.setChecked(True)

        self.btn_group_effect = QButtonGroup(self)
        self.btn_group_effect.addButton(self.radio_pixelate)
        self.btn_group_effect.addButton(self.radio_blur)
        self.radio_pixelate.toggled.connect(self._on_effect_changed)
        self.radio_blur.toggled.connect(self._on_effect_changed)

        effect_layout.addWidget(self.radio_pixelate)
        effect_layout.addWidget(self.radio_blur)
        layout.addWidget(effect_group)

        # 3. モザイク / ぼかし強度スライダー
        self.group_intensity = QGroupBox("モザイクの大きさ (ブロック)")
        intensity_layout = QVBoxLayout(self.group_intensity)

        slider_row = QHBoxLayout()
        self.slider_intensity = QSlider(Qt.Orientation.Horizontal)
        self.slider_intensity.setRange(1, 100)
        self.slider_intensity.setValue(20)

        self.spin_intensity = QSpinBox()
        self.spin_intensity.setRange(1, 100)
        self.spin_intensity.setValue(20)
        self.spin_intensity.setSuffix(" px")

        self.slider_intensity.valueChanged.connect(self.spin_intensity.setValue)
        self.spin_intensity.valueChanged.connect(self.slider_intensity.setValue)
        self.slider_intensity.valueChanged.connect(self._on_intensity_changed)

        slider_row.addWidget(self.slider_intensity, 1)
        slider_row.addWidget(self.spin_intensity)
        intensity_layout.addLayout(slider_row)
        layout.addWidget(self.group_intensity)

        # 4. ブラシ太さスライダー
        self.group_brush = QGroupBox("ブラシの太さ")
        brush_layout = QVBoxLayout(self.group_brush)

        brush_slider_row = QHBoxLayout()
        self.slider_brush = QSlider(Qt.Orientation.Horizontal)
        self.slider_brush.setRange(2, 200)
        self.slider_brush.setValue(30)

        self.spin_brush = QSpinBox()
        self.spin_brush.setRange(2, 200)
        self.spin_brush.setValue(30)
        self.spin_brush.setSuffix(" px")

        self.slider_brush.valueChanged.connect(self.spin_brush.setValue)
        self.spin_brush.valueChanged.connect(self.slider_brush.setValue)
        self.slider_brush.valueChanged.connect(self._on_brush_size_changed)

        brush_slider_row.addWidget(self.slider_brush, 1)
        brush_slider_row.addWidget(self.spin_brush)
        brush_layout.addLayout(brush_slider_row)
        layout.addWidget(self.group_brush)

        # ブラシ太さはブラシツール選択時のみ有効
        self.group_brush.setEnabled(self.radio_brush.isChecked())

        # 5. アクションボタン（アンドゥ / リドゥ / 全体表示）
        action_group = QGroupBox("クイック操作")
        action_layout = QVBoxLayout(action_group)

        btn_row = QHBoxLayout()
        self.btn_undo = QPushButton("元に戻す")
        self.btn_undo.setToolTip("直前の編集を取り消します (Ctrl+Z)")
        self.btn_undo.clicked.connect(self.undo)

        self.btn_redo = QPushButton("やり直す")
        self.btn_redo.setToolTip("取り消した編集をやり直します (Ctrl+Y)")
        self.btn_redo.clicked.connect(self.redo)

        btn_row.addWidget(self.btn_undo)
        btn_row.addWidget(self.btn_redo)
        action_layout.addLayout(btn_row)

        self.btn_fit = QPushButton("画面に合わせる (Fit)")
        self.btn_fit.setToolTip("画像全体が画面に収まるよう表示します (Ctrl+0)")
        self.btn_fit.clicked.connect(self.zoom_fit)
        action_layout.addWidget(self.btn_fit)

        layout.addWidget(action_group)

        # 下部に余白
        layout.addStretch(1)

        # ショートカットガイド注記
        note = QLabel("【便利機能】\n・Space+ドラッグ: 画面移動\n・ホイール: 拡大/縮小\n・Ctrl+V: クリップボード貼付\n・Ctrl+C: 画像コピー")
        note.setStyleSheet("color: #888; font-size: 11px; line-height: 1.4;")
        layout.addWidget(note)

        return panel

    def _create_actions(self):
        """メニューおよびツールバー用アクションの生成"""
        # ファイル系
        self.act_open = QAction("開く (&O)...", self)
        self.act_open.setShortcut(QKeySequence.StandardKey.Open)
        self.act_open.setStatusTip("画像ファイルを開きます")
        self.act_open.triggered.connect(lambda: self.open_file())

        self.act_open_folder = QAction("フォルダを開く (&D)...", self)
        self.act_open_folder.setShortcut(QKeySequence("Ctrl+Shift+O"))
        self.act_open_folder.setStatusTip("フォルダ内の画像を一覧にして開きます")
        self.act_open_folder.triggered.connect(lambda: self.open_folder())

        self.act_paste = QAction("クリップボードから貼り付け (&V)", self)
        self.act_paste.setShortcut(QKeySequence.StandardKey.Paste)
        self.act_paste.setStatusTip("クリップボードの画像を新規読み込みします")
        self.act_paste.triggered.connect(self.paste_from_clipboard)

        self.act_save = QAction("上書き保存 (&S)", self)
        self.act_save.setShortcut(QKeySequence.StandardKey.Save)
        self.act_save.setStatusTip("現在のファイルへ保存します")
        self.act_save.triggered.connect(self.save_file)

        self.act_save_as = QAction("名前を付けて保存 (&A)...", self)
        self.act_save_as.setShortcut(QKeySequence.StandardKey.SaveAs)
        self.act_save_as.setStatusTip("新しい名前・形式で画像を保存します")
        self.act_save_as.triggered.connect(self.save_file_as)

        self.act_save_quality = QAction("保存品質 (JPEG / WebP) (&Q)...", self)
        self.act_save_quality.setStatusTip("JPEG / WebP で保存するときの品質を変更します")
        self.act_save_quality.triggered.connect(self.choose_save_quality)

        self.act_copy = QAction("画像をコピー (&C)", self)
        self.act_copy.setShortcut(QKeySequence.StandardKey.Copy)
        self.act_copy.setStatusTip("編集後画像をクリップボードにコピーします")
        self.act_copy.triggered.connect(self.copy_to_clipboard)

        self.act_exit = QAction("終了 (&X)", self)
        self.act_exit.setShortcut(QKeySequence("Alt+F4"))
        self.act_exit.setStatusTip("アプリケーションを終了します")
        self.act_exit.triggered.connect(self.close)

        # 編集系
        self.act_undo = QAction("元に戻す (&U)", self)
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_undo.setStatusTip("直前の操作を取り消します")
        self.act_undo.triggered.connect(self.undo)

        self.act_redo = QAction("やり直す (&R)", self)
        self.act_redo.setShortcut(QKeySequence.StandardKey.Redo)
        self.act_redo.setStatusTip("取り消した操作をやり直します")
        self.act_redo.triggered.connect(self.redo)

        # 表示系
        self.act_zoom_in = QAction("拡大 (&I)", self)
        self.act_zoom_in.setShortcut(QKeySequence.StandardKey.ZoomIn)
        self.act_zoom_in.setStatusTip("画像を拡大します")
        self.act_zoom_in.triggered.connect(self.canvas.zoom_in)

        self.act_zoom_out = QAction("縮小 (&O)", self)
        self.act_zoom_out.setShortcut(QKeySequence.StandardKey.ZoomOut)
        self.act_zoom_out.setStatusTip("画像を縮小します")
        self.act_zoom_out.triggered.connect(self.canvas.zoom_out)

        self.act_zoom_100 = QAction("等倍 (100%)", self)
        self.act_zoom_100.setShortcut(QKeySequence("Ctrl+1"))
        self.act_zoom_100.setStatusTip("画像を等倍(100%)で表示します")
        self.act_zoom_100.triggered.connect(self.canvas.zoom_original)

        self.act_zoom_fit = QAction("ウィンドウに合わせる", self)
        self.act_zoom_fit.setShortcut(QKeySequence("Ctrl+0"))
        self.act_zoom_fit.setStatusTip("ウィンドウサイズに画像を自動フィットさせます")
        self.act_zoom_fit.triggered.connect(self.zoom_fit)

        # テーマ系
        self.act_theme_dark = QAction("🌙 ダークモード (&D)", self)
        self.act_theme_dark.setCheckable(True)
        self.act_theme_dark.setChecked(self.theme_mode == ThemeMode.DARK)
        self.act_theme_dark.setStatusTip("外観をダークモードに切り替えます")
        self.act_theme_dark.triggered.connect(lambda: self.set_theme(ThemeMode.DARK))

        self.act_theme_light = QAction("☀️ ライトモード (&L)", self)
        self.act_theme_light.setCheckable(True)
        self.act_theme_light.setChecked(self.theme_mode == ThemeMode.LIGHT)
        self.act_theme_light.setStatusTip("外観をライトモードに切り替えます")
        self.act_theme_light.triggered.connect(lambda: self.set_theme(ThemeMode.LIGHT))

        self.theme_action_group = QActionGroup(self)
        self.theme_action_group.addAction(self.act_theme_dark)
        self.theme_action_group.addAction(self.act_theme_light)

        # 自動検出系
        self.act_auto_detect = QAction("候補を検出 (&D)", self)
        self.act_auto_detect.setShortcut(QKeySequence("Ctrl+D"))
        self.act_auto_detect.setStatusTip("モザイク対象の候補を自動検出して枠で表示します（まだ画像は変更しません）")
        self.act_auto_detect.triggered.connect(self.auto_detect)

        self.act_apply_candidates = QAction("候補をすべて適用", self)
        self.act_apply_candidates.setShortcuts([QKeySequence("Ctrl+Return"), QKeySequence("Ctrl+Enter")])
        self.act_apply_candidates.setStatusTip("表示中の候補すべてに、現在の効果と強度を適用します")
        self.act_apply_candidates.triggered.connect(self.apply_candidates)

        self.act_clear_candidates = QAction("候補をクリア", self)
        self.act_clear_candidates.setStatusTip("表示中の候補をすべて破棄します")
        self.act_clear_candidates.triggered.connect(self.clear_candidates)

        self.act_full_auto = QAction("フルオート (検出→適用→保存)", self)
        self.act_full_auto.setShortcut(QKeySequence("Ctrl+Shift+A"))
        self.act_full_auto.setStatusTip(
            "検出・適用・保存を自動で行います（フォルダを開いているときは一覧の全画像を「<フォルダ名>_mosaic」へ一括保存）"
        )
        self.act_full_auto.triggered.connect(self.full_auto)

        # 検出対象（チェックした種類だけを候補にする）
        self.label_actions = {}
        for key, title, _labels, default in LABEL_GROUPS:
            action = QAction(title, self)
            action.setCheckable(True)
            action.setChecked(default)
            action.setStatusTip(f"「{title}」を自動検出の対象にします")
            self.label_actions[key] = action

        self.act_reset_rotation = QAction("回転を解除", self)
        self.act_reset_rotation.setStatusTip("選択中の候補の回転を解除し、軸に平行な矩形に戻します")
        self.act_reset_rotation.triggered.connect(self.reset_candidate_rotation)

        # ヘルプ系
        self.act_about = QAction("このアプリについて (&A)", self)
        self.act_about.setStatusTip("バージョン情報と説明を表示します")
        self.act_about.triggered.connect(self._show_about_dialog)

    def _create_menus(self):
        """メニューバーの構築"""
        mb = self.menuBar()

        # ファイルメニュー
        m_file = mb.addMenu("ファイル (&F)")
        m_file.addAction(self.act_open)
        m_file.addAction(self.act_open_folder)
        m_file.addAction(self.act_paste)
        m_file.addSeparator()
        m_file.addAction(self.act_save)
        m_file.addAction(self.act_save_as)
        m_file.addAction(self.act_save_quality)
        m_file.addAction(self.act_copy)
        m_file.addSeparator()
        m_file.addAction(self.act_exit)

        # 編集メニュー
        m_edit = mb.addMenu("編集 (&E)")
        m_edit.addAction(self.act_undo)
        m_edit.addAction(self.act_redo)
        m_edit.addSeparator()
        m_edit.addAction(self.act_auto_detect)
        m_edit.addAction(self.act_apply_candidates)
        m_edit.addAction(self.act_clear_candidates)
        m_edit.addAction(self.act_reset_rotation)
        m_labels = m_edit.addMenu("検出対象 (&T)")
        for action in self.label_actions.values():
            m_labels.addAction(action)
        m_edit.addSeparator()
        m_edit.addAction(self.act_full_auto)

        # 表示メニュー
        m_view = mb.addMenu("表示 (&V)")
        m_view.addAction(self.act_zoom_in)
        m_view.addAction(self.act_zoom_out)
        m_view.addAction(self.act_zoom_100)
        m_view.addAction(self.act_zoom_fit)
        m_view.addSeparator()

        m_theme = m_view.addMenu("テーマ (&T)")
        m_theme.addAction(self.act_theme_dark)
        m_theme.addAction(self.act_theme_light)

        # ヘルプメニュー
        m_help = mb.addMenu("ヘルプ (&H)")
        m_help.addAction(self.act_about)

    def _create_toolbar(self):
        """上部ツールバーの構築"""
        tb = QToolBar("主要ツール", self)
        tb.setMovable(False)
        tb.setIconSize(QSize(20, 20))
        self.addToolBar(tb)

        tb.addAction(self.act_open)
        tb.addAction(self.act_open_folder)
        tb.addAction(self.act_save)
        tb.addSeparator()
        tb.addAction(self.act_copy)
        tb.addAction(self.act_paste)
        tb.addSeparator()
        tb.addAction(self.act_undo)
        tb.addAction(self.act_redo)
        tb.addSeparator()
        tb.addAction(self.act_zoom_in)
        tb.addAction(self.act_zoom_out)
        tb.addAction(self.act_zoom_fit)

        # 2段目: 自動検出（サイドパネルの縦幅を増やさないためツールバーに配置）
        self.addToolBarBreak()
        tb_detect = QToolBar("自動検出", self)
        tb_detect.setMovable(False)
        self.addToolBar(tb_detect)

        # フルオートは先頭に置く（ツールバーが幅に収まらないと末尾から「»」へ隠れるため）
        self.btn_full_auto = QPushButton("▶ フルオート")
        self.btn_full_auto.setToolTip(
            "検出 → 適用 → 保存 を自動で行います（Ctrl+Shift+A）\n"
            "フォルダを開いているときは一覧の全画像を一括処理し、進捗を表示します（途中で中止できます）\n"
            "　保存先: フォルダ内の「<フォルダ名>_mosaic」へ同じファイル名で保存（候補なしの画像もそのままコピー）\n"
            "　モザイクの大きさは画像ごとに長辺の1%（200px以下は2px）です\n"
            "単体の画像のときは「元の名前_mosaic」として同じフォルダへ保存します。元画像は上書きしません"
        )
        self.btn_full_auto.setStyleSheet("font-weight: bold; padding: 2px 10px;")
        self.btn_full_auto.clicked.connect(self.full_auto)
        tb_detect.addWidget(self.btn_full_auto)
        tb_detect.addSeparator()

        tb_detect.addWidget(QLabel(" 自動検出: "))

        self.combo_detect_model = QComboBox()
        self.combo_detect_model.addItem("アニメ・イラスト", "anime")
        self.combo_detect_model.addItem("実写 (NudeNet)", "nudenet")
        self.combo_detect_model.setToolTip("検出に使うモデル。アニメ・イラスト調の画像は「アニメ・イラスト」を選びます")
        tb_detect.addWidget(self.combo_detect_model)

        self.combo_orient = QComboBox()
        self.combo_orient.addItem("四角（軸に平行）", ORIENT_NONE)
        self.combo_orient.addItem("回転: 再検出", ORIENT_REDETECT)
        self.combo_orient.addItem("回転: 輪郭抽出", ORIENT_GRABCUT)
        self.combo_orient.addItem("回転: エッジ向き", ORIENT_EDGES)
        self.combo_orient.setCurrentIndex(self.combo_orient.findData(ORIENT_GRABCUT))  # 既定: 輪郭抽出
        self.combo_orient.setToolTip(
            "枠の形。斜めの対象には「回転」を選ぶと、対象の向きに合わせた枠になります。"
            "推定が効かない・効果が小さい対象は四角のままです。「再検出」は検出を繰り返すため少し時間がかかります"
        )
        tb_detect.addWidget(self.combo_orient)

        self.spin_detect_score = QSpinBox()
        self.spin_detect_score.setRange(5, 95)
        self.spin_detect_score.setValue(int(round(DEFAULT_MIN_SCORE * 100)))
        self.spin_detect_score.setPrefix("信頼度 ")
        self.spin_detect_score.setSuffix(" %")
        self.spin_detect_score.setToolTip("この信頼度以上の検出だけを候補にします。下げると見逃しが減り、誤検出が増えます")
        tb_detect.addWidget(self.spin_detect_score)

        self.spin_detect_margin = QSpinBox()
        self.spin_detect_margin.setRange(0, 50)
        self.spin_detect_margin.setValue(0)
        self.spin_detect_margin.setPrefix("余白 ")
        self.spin_detect_margin.setSuffix(" %")
        self.spin_detect_margin.setToolTip("検出した矩形を、幅・高さに対するこの割合だけ外側へ広げます")
        tb_detect.addWidget(self.spin_detect_margin)

        tb_detect.addAction(self.act_auto_detect)
        tb_detect.addAction(self.act_apply_candidates)
        tb_detect.addAction(self.act_clear_candidates)

        # 3段目: 選択中の候補の編集（回転・伸縮）
        self.addToolBarBreak()
        tb_edit = QToolBar("候補の編集", self)
        tb_edit.setMovable(False)
        self.addToolBar(tb_edit)

        tb_edit.addWidget(QLabel(" 選択中の候補: "))

        self.spin_cand_angle = QDoubleSpinBox()
        self.spin_cand_angle.setRange(-180.0, 180.0)
        self.spin_cand_angle.setDecimals(1)
        self.spin_cand_angle.setSingleStep(1.0)
        self.spin_cand_angle.setWrapping(True)
        self.spin_cand_angle.setPrefix("角度 ")
        self.spin_cand_angle.setSuffix(" °")
        self.spin_cand_angle.setToolTip("時計回りが正。Alt+ホイールでも回せます（上方向 = 時計回り）")
        self.spin_cand_angle.setKeyboardTracking(False)
        self.spin_cand_angle.valueChanged.connect(self._on_candidate_angle_changed)
        tb_edit.addWidget(self.spin_cand_angle)

        self.spin_cand_w = QSpinBox()
        self.spin_cand_w.setRange(2, 20000)
        self.spin_cand_w.setPrefix("幅 ")
        self.spin_cand_w.setSuffix(" px")
        self.spin_cand_w.setToolTip("回転後の枠から見た幅（中心は動かず、左右に伸縮します）")
        self.spin_cand_w.setKeyboardTracking(False)
        self.spin_cand_w.valueChanged.connect(self._on_candidate_width_changed)
        tb_edit.addWidget(self.spin_cand_w)

        self.spin_cand_h = QSpinBox()
        self.spin_cand_h.setRange(2, 20000)
        self.spin_cand_h.setPrefix("高さ ")
        self.spin_cand_h.setSuffix(" px")
        self.spin_cand_h.setToolTip("回転後の枠から見た高さ（中心は動かず、上下に伸縮します）")
        self.spin_cand_h.setKeyboardTracking(False)
        self.spin_cand_h.valueChanged.connect(self._on_candidate_height_changed)
        tb_edit.addWidget(self.spin_cand_h)

        tb_edit.addAction(self.act_reset_rotation)

        hint = QLabel("  枠をクリックで選択 → ドラッグで移動 / 角・辺で拡縮 / 上の丸で回転（Shift: 比率固定・15°刻み）/ 右クリックで削除")
        hint.setStyleSheet("color: #888; font-size: 11px;")
        tb_edit.addWidget(hint)

        self._refresh_candidate_editors()
