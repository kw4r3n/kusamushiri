# kusamushiri（草むしり）🌱

X (Twitter) アカウントを手入れするデスクトップアプリです。

[English](README.md) | 日本語

自分の X アカウントのポストをまとめて削除したり、リポストを解除したりできます。
ブラウザ自動操作 (Playwright) と GUI (Qt / PySide6) を使い、条件に合うポストを **一覧で確認してから** 削除します。

![画面例](docs/design/gui-populated.png)

> [!WARNING]
> - **削除したポストは元に戻せません。** 実行前に一覧をよく確認してください。念のため、先に X の「データのアーカイブ」をダウンロードしておくことをおすすめします。
> - 本ツールは X Corp. とは無関係の非公式ツールです。ブラウザの自動操作は X の利用規約に抵触する可能性があり、アカウントが制限される場合があります。**自己責任でご利用ください。**
> - パスワードをツールが扱うことはありません。ログインは開いたブラウザで手動で行い、ログイン状態はお使いの PC 内にだけ保存されます。

> [!NOTE]
> 表示言語は日本語（標準）と英語です。画面下の言語メニューで切り替え、アプリを再起動すると反映されます。

## 主な機能

**ポスト・リポスト・いいね**

- 期間（日付範囲、または「○日より前」）、いいね数、返信数、メディアの有無、リプライのみ、含む／除外キーワードで絞り込み
- 通常ポストの削除、リポストの解除、いいねの取り消し
- 実行前に一覧と本文プレビューで確認し、チェックした項目だけを実行
- チェックした項目を、削除前の控えとして CSV / JSON に保存
- X の「データのアーカイブ」から読み込み、検索では見つからない古いポストも対象にできます（古い順にも対応。このアプリで削除済みのポストは除外）

**フォロー中のアカウント**

- フォローリストを CSV（Excel 対応）または JSON で書き出し
- フォロー中のアカウントを一覧で確認し（相互フォローは除外可能）、チェックしたものだけフォロー解除
- 最終ポスト日を取得し、プロファイルごとに記録して並べ替え

**安全性と複数アカウント**

- 実行間隔の調整、すばやい中止、利用制限（HTTP 429）への自動待機
- 安全に再送できる失敗だけの回数制限付き再試行と、未処理分の再開
- X が「削除済み」と返したポストは自動でスキップ
- アカウントごとに独立したブラウザプロファイルを使い、複数アカウントを切り替え

## インストール

### ビルド済みアプリ（おすすめ）

[Releases](https://github.com/kw4r3n/kusamushiri/releases) から OS に合ったファイルをダウンロードして展開します。

| OS | ファイル | 起動方法 |
|---|---|---|
| Windows | `kusamushiri-windows-x64.zip` | 展開した `kusamushiri` フォルダ内の `kusamushiri.exe` |
| macOS (Apple Silicon) | `kusamushiri-macos-arm64.zip` | `kusamushiri.app` |
| Linux | `kusamushiri-linux-x64.tar.gz` | 展開した `kusamushiri/kusamushiri` |

- 初回の「ブラウザ起動」時に Chromium（約 150MB）を自動でダウンロードします。
- アプリは署名されていないため、初回起動時に警告が出ることがあります。
  - Windows: SmartScreen で「詳細情報」→「実行」
  - macOS: `.app` を右クリック →「開く」。それでも開けない場合は `xattr -dr com.apple.quarantine kusamushiri.app`

### ソースから実行

[uv](https://docs.astral.sh/uv/) を使います（Python 3.11 は uv が自動で用意します）。

```bash
git clone https://github.com/kw4r3n/kusamushiri.git
cd kusamushiri
uv run kusamushiri
```

`start-kusamushiri.bat`（Windows）や `start-kusamushiri.sh`（Linux/macOS）をダブルクリックしても起動できます。
pip を使う場合は `pip install .` のあと `kusamushiri` で起動します。

## 使い方（GUI）

1. アプリを起動し、対象の X アカウント ID と絞り込み条件を入力します。
2. 「ブラウザ起動＆ログイン」を押し、開いたブラウザで X に手動でログインします。
3. 「ポストを収集＆プレビュー」を押すと、条件に合うポストが一覧に表示されます。
4. 実行したい行にチェックを入れます（全選択も可能）。本文はプレビューで確認できます。
5. 「選択項目を削除/解除」を押して実行します。

停止したときは、詳細を確認して残りの項目を再開できます（[安全性と再開のしくみ](#安全性と再開のしくみ)を参照）。

### 絞り込みのヒント

- **含むキーワード**: いずれかを本文に含むポストだけを一覧にします。
- **除外キーワード**: 一致するポストを一覧に入れません。残したいポストの保護に使えます。
- キーワードの複数指定はカンマ（`,` または `、`）区切りです。大文字／小文字と全角／半角は区別しません。判定はタイムラインに表示された本文で行うため、「さらに表示」で折りたたまれた部分は対象外です。
- **投稿日**: 「この日以降」「この日以前」を個別に指定でき、両方を有効にすると期間内のポストだけが対象です。日付は指定日を含み、PC のタイムゾーン（日本なら JST）で判定します。
- **メディア条件**: 「画像・動画なしのみ」を選ぶと、メディアを含まないポストだけを一覧にします。
- **対象種別**: 「リポストのみ」や「通常ポスト + リポスト」を選べます。リポスト行は削除ではなくリポスト解除になります。
- **削除/解除間隔**: 各項目の実行間隔を秒で指定します。`0` にすると待機なしで連続実行します。

### アカウント（プロファイル）

- 「プロファイル追加」で名前を入力すると、独立したブラウザプロファイルが作られます。追加後は「ブラウザ起動＆ログイン」でそのアカウントにログインしてください。
- 「プロファイル選択」で切り替えます。ログイン状態と設定（絞り込み条件など）はプロファイルごとに保存されます。
- ブラウザ停止中は「名前変更」「プロファイル削除」を使えます。削除されるのはこのアプリ内のログイン情報と設定だけで、X のアカウントやポストは消えません。`default` は名前変更も削除もできません。
- ログイン確認時に、ログイン中のアカウント名が入力欄と違えば警告します。入力欄が空なら自動で補完します。
- プロファイルと設定はユーザーデータ用フォルダ（Windows: `%LOCALAPPDATA%\kusamushiri`、Linux: `~/.local/share/kusamushiri`）に保存されます。ログも専用のログ用フォルダに保存されます。

### CLI の TOML 設定を GUI で使う

ブラウザと処理を停止し、右上の「TOML設定を読み込む」から `kusamushiri*.toml` を選びます。
指定されたプロファイルへ切り替わり、収集条件・削除間隔・待機／通信の設定が反映されます。
読み込むだけでは収集も削除も行わず、元の TOML も変更しません。設定を確認してログインし、収集して、チェックした項目だけを実行してください。

- `confirm = false` や `headless = true` でも、GUI ではブラウザを表示し、削除前に確認します。
- `[delete]` がなければ「削除/解除を有効にする」はオフです。削除するときは自分で有効にしてください。
- `older_than_days` は「○日より前」の相対条件として読み込み、収集する日の日付で判定します。別の日に読み直す必要はありません。
- `archive` があれば、収集ボタンでそのファイルを読み込みます。X から収集するには「アーカイブのパス」を空にします。
- `archive` と `output_dir` の相対パスは、TOML のあるフォルダが基準です。`output_dir` は「チェック項目を保存」の初期保存先で、自動保存はしません。
- 通信ポリシーと補助通信の制限方式は、ブラウザ起動前に適用されます。変更するときはブラウザを停止してください。
- GUI の範囲や形式に収まらない値（32ビット整数の範囲外、小数12桁を超える精度、カンマを含むキーワードなど）は、丸めずに読み込みエラーにします。失敗しても現在の設定と一覧はそのままです。

## コマンドライン版（CLI）

配布ファイルには `kusamushiri-cli` も入っています。追加のインストールは不要です。

| 環境 | 実行ファイル |
|---|---|
| Windows | `kusamushiri-cli.exe` |
| macOS | `kusamushiri.app/Contents/MacOS/kusamushiri-cli` |
| ソースから | `uv run kusamushiri-cli` |

### かんたんな使い方: 質問に一度答えて、あとは繰り返す

`kusamushiri-cli` を引数なしで起動します（Windows では `kusamushiri-cli.exe` をダブルクリック）。
プロファイル、条件（「30日より前」「残したいキーワード」など）、削除まで行うかを質問され、答えを `kusamushiri.toml` に保存して、次の順に実行します。

1. 必要ならログインします（初回はブラウザが開きます）。
2. 条件に合うポストを集め、一覧を `kusamushiri-lists/posts-<日時>.csv` に保存します。
3. 先頭の数件を表示し、削除してよいかを確認します。答える前に CSV の行を消せば、その行は対象外です（ファイルに残った行だけを実行します）。

2回目以降は、起動すると保存済みの設定を使うか聞かれます。`kusamushiri-cli run kusamushiri.toml` でも実行できます。
用途別に設定を分けたいとき（古いポスト用、いいね用など）は、「新しい設定を作る」で `likes` のような名前を付けます。`kusamushiri-likes.toml` として保存され、次回からは今のフォルダにある `kusamushiri*.toml` の一覧から選べます。`kusamushiri-cli run kusamushiri-likes.toml` で直接実行もできます。

設定ファイルはコメント付きのテキストなので、エディタで条件を変えられます。

- `[delete]` を書かなければ、一覧の保存だけを行います。
- `[delete]` に `confirm = false` を書くと、確認なしで実行します（定期実行向け）。
- アーカイブから読むときは、`[collect]` の `order = "oldest"`（古い順）または `"newest"`（新しい順）で順番を選べます。

削除する設定の最小例です。

```toml
[delete]
interval = 3.0
confirm = true
```

質問形式で設定を作り直すと、ファイルとコメントが上書きされます。コメントを残したまま不足項目だけ足したい場合は、[詳細設定](#詳細設定)の `update-recipe` を使ってください。

### 個別のコマンド

```bash
kusamushiri-cli login --profile main                 # 開いたブラウザで一度だけ手動ログイン
kusamushiri-cli collect --profile main --headless --older-than 30 --exclude 残す -o posts.json
kusamushiri-cli archive twitter-archive.zip --profile main --order oldest -o old.json
kusamushiri-cli delete posts.json --profile main --headless --dry-run   # 対象の表示のみ
kusamushiri-cli delete posts.json --profile main --headless --interval 3 --failed-output failed.json
kusamushiri-cli following --profile main --skip-mutual -o follows.csv
kusamushiri-cli last-posts follows.csv --profile main -o follows.csv
kusamushiri-cli unfollow follows.csv --profile main --headless
```

- 一覧はアプリが書き出すのと同じ CSV / JSON で、プロファイルもアプリと共通です。
- `login` は常にウィンドウを表示します。ほかのコマンドは `--headless` でウィンドウなしで動き、未ログインなら中止します。
- Linux で Xvfb が入っていれば、`--headless` は見えない仮想 X11 画面で通常の Chromium を動かします。入っていなければ、Chromium の新しいヘッドレスモードを通常ブラウザと同じユーザーエージェントで使います。どちらも既定の `HeadlessChrome` という名乗りを避けます（X が別扱いして一部のページ要求を拒否したため）。うまくいかない場合は `--headless` なしで試してください。
- `delete` と `unfollow` は実行前に確認します。無人で実行するときは `--yes` を付けます。
- `--dry-run` は対象の行を表示するだけで、ブラウザの起動や記録の書き込みはしません。
- Ctrl+C で現在の項目の後に停止し、もう一度押すと即中断します。
- メッセージは日本語です。英語にするには `--lang en` を付けます。
- 終了コード: `0` 成功、`1` 一部失敗、`2` 入力エラー、`130` 中断（利用制限による停止を含む）。
- 各オプションは `kusamushiri-cli COMMAND --help` で確認できます。

## 安全性と再開のしくみ

削除・解除は、次のルールで進みます。

**実行間隔と利用制限**

- 初期値は、項目間隔3秒、新しく完了を確認した25件ごとに120秒の休止です。X が安全と示した値ではなく、控えめな出発点です。
- HTTP 420/429 を受けると、`Retry-After`（なければ `x-rate-limit-reset`）の期限まで待ちます。長く待つ間はブラウザをオフラインにし、新しい通信が X に届かないようにします。
- 期限は実行記録に保存されるため、中断して再起動しても、期限前には再接続しません。
- 期限がない制限では、120・240・480秒の休止を最大3回まで行い、それでも続けば停止します。1回の待機が上限（既定1800秒）を超える場合も停止します。
- 制限を受けた後は、項目間隔を最低5秒にします。

**すでに削除されているポスト**

X が「削除済み」と明示した場合は、失敗にせず自動でスキップします。具体的には、HTTP 404/410 の場合と、そのポスト ID への `TweetDetail` / `TweetResultByRestId` が削除済みと答えた場合です。削除済みの `post` は `deleted-posts.json` にも記録します。非公開・凍結・利用制限・読み取り不能の応答は、削除済みとは扱いません。

**停止したときの扱い**

- 何も送っていない停止（送信前の利用制限、送信前の `blocked` / `auth` など）は「未処理（pending）」として記録され、次回そのまま再開できます。
- 送信した可能性がある結果（`inflight`、`ambiguous`、削除要求を送った後の `blocked` / `auth` / `permanent`）は、重複を避けるため保留します。X で実際の状態を確認してから、`kusamushiri-cli resolve` で結果を記録してください。
- 認証・権限・恒久エラーと、結果不明は自動では再送しません。
- 安全に再送できる失敗だけは、1項目につき最大3回まで再試行します。
- `--failed-output` には、失敗した行と未処理の行が保存されます。

状態は `kusamushiri-cli progress --profile 名前` で確認できます（ブラウザは開きません）。クラッシュで残ったロックは `recover` で解除します。実行記録 `action-progress.json` を手で編集したり、消したりしないでください。待機期限や他の記録が失われます。手順の詳細は [停止と復旧](docs/stop-resume.md) を参照してください。

## 詳細設定

<details>
<summary>待機・再試行・通信の設定</summary>

通常は `[delete]` の `interval` と `confirm` だけで十分です。それ以外は上級者向けの調整項目で、省略すれば既定値が使われます。

- GUI では「運用設定」ダイアログの「待機・再試行設定」で設定でき、プロファイルごとに保存されます（TOML とは自動で同期しません）。
- CLI では `delete` / `run` のオプション、TOML では `[delete]` で設定します。
- 優先順位は **明示した CLI オプション → TOML の値 → 既定値** です。CLI で上書きしても TOML は書き換わりません。
- `delete リスト --recipe ファイル` が読むのは待機・再試行の値だけです。収集フィルター、プロファイル、headless、確認省略は引き継ぎません。
- 実行記録の待機期限は設定ではなく実行状態です。TOML や CLI を変えても消えず、サーバーの `Retry-After` より早く再接続することもありません。

| `[delete]` | CLI | 単位 | 初期値 |
|---|---|---|---:|
| `interval` | `--interval` | 項目間の秒数 | 3 |
| `confirm` | `run` の TOML 設定。直接の `delete` は `--yes` | 真偽値 | true |
| `batch_size` | `--batch-size` | 新しく完了を確認した件数ごとに休止（0で休止なし） | 25 |
| `batch_pause` | `--batch-pause` | 秒 | 120 |
| `max_retries` | `--max-retries` | 項目ごとの追加再試行回数 | 3 |
| `retry_delay` | `--retry-delay` | 秒（以降は2倍） | 60 |
| `retry_max_delay` | `--retry-max-delay` | 秒（再試行・休止の待機増加の上限） | 900 |
| `retry_max_wait` | `--retry-max-wait` | 1回の必要待機の上限秒数 | 1800 |
| `wait_limit_mode` | `--wait-limit-mode` | per-wait / total（旧累計方式） | per-wait |
| `max_cooldowns` | `--max-cooldowns` | サーバー期限がない休止の回数 | 3 |
| `cooldown_delay` | `--cooldown-delay` | 秒（以降は2倍） | 120 |
| `rate_limit_interval` | `--rate-limit-interval` | 制限後の最低項目間隔（秒） | 5 |
| `interval_jitter` | `--interval-jitter` | 固定間隔へ足すランダム0〜指定秒（0で無効） | 0 |
| `ancillary_rate_limit_mode` | `--ancillary-rate-limit-mode` | global / isolate-known | global |
| `traffic_policy` | `--traffic-policy` | off / report / enforce | off |

間隔を8秒にして、ほかは既定値のままにする例です。

```toml
[delete]
interval = 8.0
confirm = true
batch_size = 25
batch_pause = 120.0
max_retries = 3
retry_max_wait = 1800.0
ancillary_rate_limit_mode = "global"   # 明示的に選ぶ場合は "isolate-known"
```

[examples/delete-tuning.toml](examples/delete-tuning.toml) にも説明付きの例があります。`[delete]` を二重に書かず、既存の `[delete]` の中にキーを足してください。値の範囲は次のとおりです。

- 再試行・休止の回数: 整数 0〜20
- `batch_size`: 整数 0〜10000
- 待機・秒数: 0 以上の有限の数。0 は該当するローカルの待機だけを無効にします
- `retry_max_wait` を 0 にすると、必要な待機が生じた時点で期限を保存して停止します
- 待機増加の上限（`retry_max_delay`）を 0 以外にする場合は、両方の初期待機（`retry_delay`・`cooldown_delay`）以上にしてください

回数を増やすだけでは、制限が解除されたことの確認になりません。制限が繰り返される場合は、項目間隔や休止を長くしてください。

**待機方式（`wait_limit_mode`）**

既定の `per-wait` では、`retry_max_wait` は「1回の待機の上限」で、待機時間を合算しません。旧バージョンの累計方式に戻すには `wait_limit_mode = "total"`（または `--wait-limit-mode total`）を指定します。GUI は `per-wait` を使います。0秒の意味や例は [待機設定](docs/wait-settings.md) を参照してください。

**周辺通信の個別休止（`ancillary_rate_limit_mode`）**

既定の `global` では、どの HTTP 420/429 も全体の休止の契機にします。オプトインの `isolate-known` は、削除と無関係な周辺通信（`ViewerBadgeCounts`、`CreatorStudioTabBarItemQuery`、`fleetline?only_spaces=true`、`account/settings.json`）の制限を個別に扱い、その通信だけをローカルで止めて削除を続けます。

- 削除・対象の読み込み・分類できない通信の制限は、従来どおり全体休止です。
- 利用制限の枠が別であることや、削除できることを保証するものではありません。
- このモードの停止・保存処理は、独立した再レビューを受けていません。`--dry-run` で確認し、少数のポストで試してから使ってください。

**通信の許可リスト（`traffic_policy`、試験中）**

削除・解除バッチ中の通信を、名前で判定します。起動・ログイン確認・ホーム表示・収集は対象外です。

- `off`（既定）: 何も変えません。
- `report`: 通信は止めず、許可／遮断の判定を診断に記録します。
- `enforce`: 許可リストにない要求をブラウザ側で中断します。許可するのは、対象ポストのページ、`x.com` と `*.twimg.com` のスクリプト・スタイル・フォント、`TweetDetail` / `TweetResultByRestId` の GET、ログイン確認の `Viewer` の GET、確認ボタンでの削除要求1回だけです。

`enforce` では、削除要求を送る前の一時的な失敗（読み込みのタイムアウトなど）は、通常どおり `max_retries` 回まで再試行します。メニューが見つからないなどの失敗はバッチを停止しますが、何も送っていないため、次回はそのまま再開できます。通常のブラウザと通信の出方が変わり、X がこれをどう扱うかは不明です。まず `report` で記録し、少数のポストで `enforce` を試してください。

**既存の TOML に不足項目を追加する**

アプリの更新や通常の読み込みでは、TOML を書き換えません。省略した項目には現在の既定値が使われます。既定値をファイルに明示したい場合は `update-recipe` を使います。

```bash
kusamushiri-cli update-recipe kusamushiri-cleanup.toml --dry-run   # 差分の確認のみ
kusamushiri-cli update-recipe kusamushiri-cleanup.toml             # 更新（バックアップを作成）
kusamushiri-cli update-recipe --all --dry-run                       # 今のフォルダの kusamushiri*.toml をまとめて確認
```

- 既存の値・コメント・記述順は保持し、現在の既定値が決まっている不足項目だけを足します（`[delete]` がなければ追加しません）。
- 更新時は `FILE.bak-<UTC時刻>` にバックアップを作り、検証後に置き換えます。再実行しても変更やバックアップは増えません。
- 不正な TOML や不正な値があれば、何も書かずに中止します。ブラウザの起動、収集、削除は行いません。
- 引数を省略すると `kusamushiri.toml` を使います。`--all` は、今のフォルダ直下の `kusamushiri*.toml` だけが対象です（バックアップや一時ファイル名のコピーは除外）。

詳しくは [停止と復旧](docs/stop-resume.md)、[待機設定](docs/wait-settings.md)、[通信の許可リストの記録](docs/minimum-traffic-prototype.md) を参照してください。

</details>

<details>
<summary>不具合報告用の診断ログ</summary>

診断ログは自動で記録されます。記録するのは、ローカルの管理 ID、通信先の名前とメソッド、時刻、HTTP 状態、`Retry-After`、送信の有無や結果の分類です。認証情報、URL 全文とクエリ、ポスト ID、ポスト本文、応答本文、エラーメッセージは含みません。

不具合を報告するときは、アプリのログ全文ではなく、次のコマンドで取り出した抜粋を共有してください。ブラウザは起動せず、ログを読むだけです。

```bash
kusamushiri-cli diagnostics > kusamushiri-diagnostic.jsonl                 # 最新の記録
kusamushiri-cli diagnostics --summary > kusamushiri-diagnostic-summary.json # 集計
```

- `--trace <12文字のID>`、`--max-events 1000`、`--log PATH`（別のログ。直近3世代のローテーションも読めます）を指定できます。
- 最初の 429 を調べたいときは、その表示が出た時点で Ctrl+C で止めても構いません。長い休止を最後まで待つ必要はありません。
- 診断の記録によって、通信や待機が増えたり、利用制限の扱いが変わったりすることはありません。

記録される通信名の範囲は [公開エンドポイントの診断](docs/public-endpoint-diagnostics.md) にまとめています。

</details>

## 注意事項

- X の画面構成が変わると、動かなくなる可能性があります。その場合は Issue で報告してください。
- 短期間に大量のポストを削除すると、利用制限やアカウントの制限を受ける可能性があります。実行間隔には余裕をもたせてください。
- 実行中は、自動操作されているブラウザのウィンドウを操作しないでください。

## 開発

テスト・ビルドの方法は [CONTRIBUTING.md](CONTRIBUTING.md) を参照してください。GUI のデザインと画面例は [GUIデザイン](docs/design/gui-design.md) にあります。

## ライセンス

[MIT](LICENSE)
