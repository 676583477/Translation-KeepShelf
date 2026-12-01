"""Static UI strings; provider content is never passed through localization."""
LOCALES = {'zh': '中文', 'ja': '日本語', 'en': 'English'}
_ROWS = """译词库（TKS）|Translation KeepShelf (TKS)|訳の文庫（TKS）
译词库|TKS|訳の文庫
作者：神乐聪|Author: KaguraSatosi|作者：神楽聡
版本|Version|バージョン
快捷键|Hotkeys|ショートカット
数据|Data|データ
额外词库|Extra dictionary|追加辞書
无有效词库|No valid dictionary|有効な辞書はありません
刷新|Refresh|更新
外观|Theme|外観
浅色|Light|ライト
深色|Dark|ダーク
API 设置|API settings|API 設定
点击 × 时：|On close:|閉じる時：
退出程序|Exit|終了
最小化到托盘|Hide to tray|トレイに格納
⇄ 换向|⇄ Swap|⇄ 反転
常用外语|Language|言語
服务|Service|サービス
管理语言|Edit languages|言語を編集
原文|Source text|原文
缩写建议|Name suggestions|英語名の候補
用当前模型重译|Retranslate with model|現在のモデルで再翻訳
译文|Translation|訳文
复制译文|Copy translation|訳文をコピー
英文命名与缩写|English names and abbreviations|英語名と略称
完整名称|Full name|正式名
首字母缩写|Initials|頭字語
易读短名|Short name|短い名前
复制|Copy|コピー
本地优先 · 仅缓存未命中或显式重译时请求服务。不会修改或重命名文件。|Local first · Only missing results or explicit retranslations use the service. Files are never modified or renamed.|ローカル優先。未保存の結果の取得時または再翻訳時のみ通信します。ファイルの変更や改名は行いません。
翻译并获取建议|Translate + names|翻訳して候補を取得
翻译|Translate|翻訳
未选择外语|No language selected|言語が選択されていません
等待翻译|Waiting for translation|翻訳待ち
尚无结果|No result yet|結果はまだありません
按所选用途提供完整名称、缩写和短名。|Full name, initials and short name for the selected use.|用途に合った正式名・頭字語・短い名前を表示します。
正在处理…|Working…|処理中…
请先添加一种外语。|Add a language first.|先に言語を追加してください。
仅译入英语时可使用缩写建议。|Name suggestions are available only when translating into English.|英語に訳す場合のみ名前の候補を利用できます。
就绪|Ready|準備完了
已复制。|Copied.|コピーしました。
管理常用语言|Favorite languages|よく使う言語
选择显示在常用外语栏的语言|Choose the languages shown in the toolbar.|ツールバーに表示する言語を選んでください。
应用|Apply|適用
仅当前进程保存密钥；勾选后用 Windows DPAPI 加密保存。|Keys stay in memory unless saved with Windows DPAPI encryption.|キーは通常メモリ内のみで保持し、保存時には Windows DPAPI で暗号化します。
无法解密已存密钥。请重新输入后应用。|Saved key could not be decrypted. Enter it again and apply.|保存済みのキーを復号できません。入力し直して適用してください。
服务商|Provider|プロバイダー
接口基础地址（预设）|Base URL (preset)|ベース URL（固定）
模型 ID|Model ID|モデル ID
API Key（密钥）|API key|API キー
记住此服务商的密钥（仅当前 Windows 用户）|Remember this provider’s key for this Windows user|この Windows ユーザー用にキーを保存
设置未能保存，请检查软件目录权限或系统加密服务。|Could not save settings. Check folder permissions and Windows encryption.|設定を保存できません。フォルダーの権限と Windows の暗号化機能を確認してください。
设置已应用，未请求 API。|Settings applied. No API request was sent.|設定を適用しました。API リクエストは送信していません。
应用设置|Apply settings|設定を適用
请先输入原文并选择外语。|Enter source text and select a language.|原文を入力して言語を選択してください。
正在检查记录并处理请求…|Checking local records and processing…|保存済みの記録を確認して処理しています…
命名建议未取得，译文已保留。 请检查模型 ID、密钥、网络和目录权限。|Name suggestions failed; the translation was kept. Check the model ID, key, network and folder permissions.|名前の候補を取得できませんでした。訳文は保持されています。モデル ID、キー、接続、フォルダーの権限を確認してください。
未取得新译文，原有记录不变。 请检查模型 ID、密钥、网络和目录权限。|No new translation. Existing records are unchanged. Check the model ID, key, network and folder permissions.|新しい訳文を取得できませんでした。保存済みの記録に変更はありません。モデル ID、キー、接続、フォルダーの権限を確認してください。
请检查API是否可用。|Please check whether the API is available.|APIが利用可能か確認してください。
先前请求已结束；当前输入尚未翻译。|Previous request finished. The edited text has not been translated.|前の処理が終了しました。変更後の原文はまだ翻訳されていません。
词汇|Term|単語
其他翻译|Other translations|その他の訳
句子|Sentence|文
译文已就绪。|Translation ready.|翻訳が完了しました。
文件夹名 · 无扩展名|Folder name · No extension|フォルダー名 · 拡張子なし
文件名主体 · 保留扩展名|File stem · Keep extension|ファイル名 · 拡張子を保持
人物名 · 按意象创作|Character name · Based on imagery|人物名 · イメージに基づく名前
托盘图标不可用；窗口保持打开。|Tray icon unavailable; the window will stay open.|トレイアイコンが使えないため、ウィンドウを開いたままにします。
托盘尚未就绪；窗口保持打开。|Tray icon is not ready; the window will stay open.|トレイの準備中です。ウィンドウを開いたままにします。
托盘图标不可用；窗口保持打开。可选择「退出程序」。|Tray icon unavailable. The window will stay open; select Exit to quit.|トレイを利用できません。終了するには「終了」を選んでください。
显示译词库|Show Translation KeepShelf|訳の文庫を表示
启动失败。请从可写目录运行，并检查 data 数据库和依赖。|Startup failed. Run from a writable folder and check the data directory and dependencies.|起動できません。書き込み可能な場所から実行し、data ディレクトリと依存関係を確認してください。
界面语言未能保存。|Could not save the interface language.|表示言語を保存できませんでした。
API 翻译|API translation|API 翻訳
保留的译文|Previous translation|保持された訳文
本地组词候选|Local compound candidate|ローカル複合語候補
本地精确命中|Exact local match|ローカル完全一致
本地近似命中（可重译纠正）|Approximate local match (retranslate to correct)|ローカル近似一致（再翻訳で修正）
本地记录|Local record|ローカル記録
文件夹|Folder|フォルダー
文件|File|ファイル
人物|Character|人物
中文|Chinese|中国語
英语|English|英語
日语|Japanese|日本語
韩语|Korean|韓国語
法语|French|フランス語
德语|German|ドイツ語
西班牙语|Spanish|スペイン語
意大利语|Italian|イタリア語
葡萄牙语|Portuguese|ポルトガル語
俄语|Russian|ロシア語
阿拉伯语|Arabic|アラビア語
泰语|Thai|タイ語
越南语|Vietnamese|ベトナム語
英语音标（IPA）|English IPA|英語の発音（IPA）
日语罗马音（赫本式）|Hepburn romaji|ヘボン式ローマ字
中文拼音（带声调）|Pinyin (tone marks)|中国語の声調付きピンイン"""
_ROWS += '''
本地词库|Local library|ローカル辞書
迁移本地词库|Move local library|ローカル辞書を移動
迁移额外词库|Move extra dictionary|追加辞書を移動
请等待当前任务完成。|Wait for the current operation to finish.|処理が終わるまでお待ちください。
校验成功后删除旧文件。|The old files will be removed after verification.|検証後に元のファイルを削除します。
以下旧文件未能清理。|These old files could not be removed.|次の元ファイルを削除できませんでした。'''
_ROWS += '\n暂无此语言的释义，可用当前模型重译。|No definition in this language yet. Retranslate to add it.|この言語の語釈はまだありません。再翻訳で追加できます。'
STRINGS = {zh: {'en': en, 'ja': ja} for zh, en, ja in (line.split('|') for line in _ROWS.splitlines())}


POS = {code: dict(zip(('zh','en','ja'), labels.split('|'))) for code, labels in {
    'noun':'名词|Noun|名詞', 'verb':'动词|Verb|動詞', 'adjective':'形容词|Adjective|形容詞',
    'adverb':'副词|Adverb|副詞', 'pronoun':'代词|Pronoun|代名詞', 'preposition':'介词|Preposition|前置詞',
    'conjunction':'连词|Conjunction|接続詞', 'interjection':'感叹词|Interjection|感動詞',
    'numeral':'数词|Numeral|数詞', 'particle':'助词|Particle|助詞', 'phrase':'短语|Phrase|句',
    'other':'其他|Other|その他'}.items()}


def text(locale, key):
    return STRINGS.get(key, {}).get(locale, key)
