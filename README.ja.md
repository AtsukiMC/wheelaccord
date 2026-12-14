# Wheel Accord

[![CI](https://github.com/AtsukiMC/wheelaccord/actions/workflows/ci.yml/badge.svg)](https://github.com/AtsukiMC/wheelaccord/actions/workflows/ci.yml)
[0.3.1 をダウンロード](https://github.com/AtsukiMC/wheelaccord/releases/tag/v0.3.1) ·
[GitHub Actions](#github-actions) · [uv.lock の例](docs/lockfile.md) · [公開事例](examples/pypi/) · [English](README.md)

**pip で「No matching distribution found」と出たら、どの Python とパッケージの組み合わせに wheel があるかを調べられます。** パッケージの配布者は、OS ごとに依存関係が違っていないかを公開前に調べ、設定の修正案を作れます。

[**オフライン対応表をダウンロード**](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-finder.html)して、保存した HTML をブラウザで開いてください。Python のインストールやログインは不要です。パッケージ名、pip のエラー、固定バージョンや範囲指定（例：`numpy>=1.26,<2`）が混在する一覧を貼り付けるか、テキストファイルをドロップします。`-c` や `-r` の参照先は読み込まず、除外した行を表示します。入力内容は外部へ送信されません。画面上部で日本語と英語を切り替えられます。

[![Windows x64 の例。NumPy 1.26.4 は Python 3.13 用の wheel がなく、3.12 なら3件すべてがそろいます。NumPy 2.1.0 への変更案も確認できます。](docs/finder.ja.png)](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-finder.html)

入力例で **3.12** を選ぶと、パッケージの版を変えずに3件すべての wheel がそろいます。Python 3.13 のまま使いたい場合は、NumPy 2.1.0 への変更案を確認して **別ファイルに保存** できます。メジャーバージョンが変わるため、[pip で依存関係を確認](docs/pins.md#check-with-your-installer)し、アプリの動作もテストしてください。

[対応表](docs/finder.md)には2026年12月13〜14日収集分の988パッケージ、83,711リリースを収録しました。ビルド済みの配布ファイル（wheel）のタグと `Requires-Python` を、CPython と OS・CPU の組み合わせ48通りで照合します。**?** はデータ不足です。wheel がなくてもソースからビルドできる場合があります。wheel が見つかっても、依存関係の解決や実行時の動作までは保証できません。

| 目的 | コマンドと詳しい手順 |
| --- | --- |
| 手元の PC や別の環境に合う wheel を現在の PyPI で探す | [`find`](docs/compatibility.md) |
| `requirements.txt` の変更案を確認し、コピーを保存する | [`pins`](docs/pins.md) |
| 授業やチームで使うパッケージだけの対応表を作る | [`bundle`](docs/finder.md#make-a-finder-for-a-class-or-a-team) |
| 配布前や公開済みの wheel の依存関係を比べる | [`check` と `pypi`](#公開前の確認と-pypi-の調査) · [GitHub Actions](docs/actions.md) |
| OS に応じて依存先を選ぶ設定案を作る | [`fix`](docs/repair.md) · [再ビルド例](examples/lock-replay/) |
| uv が選んだ wheel に絞って比べる | [`lock`](docs/lockfile.md) |

## コマンドラインで使う

[uv](https://docs.astral.sh/uv/) を使っている場合は、次の1行で専用の環境を作って実行できます。

```sh
uvx --from https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-0.3.1-py3-none-any.whl wheelaccord pypi openmm==8.5.0
```

Python 3.10 以降があれば、[wheelaccord.pyz](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord.pyz) だけでも動きます。実行前に [SHA-256 の一覧](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/SHA256SUMS)と照合してください。実行に必要な [packaging](https://packaging.pypa.io/) を同梱しています。

```sh
python wheelaccord.pyz pypi openmm==8.5.0
python wheelaccord.pyz pypi openmm==8.3.1 -o openmm.html
```

1行目は一致して **終了コード 0**、2行目は既知の差分があるため HTML を保存して **終了コード 1** になります。同じ名前のファイルがある場合は別の出力先を指定してください。

仮想環境に `wheelaccord` コマンドをインストールする場合は次を実行します。

```sh
python -m pip install https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-0.3.1-py3-none-any.whl
```

## wheel がある組み合わせを調べる

以下は[入力例の3件](docs/pins.md#walk-through-a-failure)を検証用の `requirements.txt` に書いて試すコマンドです。1行目と3行目では該当する wheel がないため、終了コードは1です。4行目を実行する前に、変更案を確認してください。

```sh
wheelaccord find numpy==1.26.4 --target windows-x64 --python 3.13
wheelaccord pins requirements.txt --preview
wheelaccord pins requirements.txt --fetch --target windows-x64 --python 3.13
wheelaccord pins requirements.txt --fetch --target windows-x64 --python 3.13 --accept numpy==2.1.0 -o requirements.review.txt
wheelaccord bundle --fetch numpy pandas requests -o workshop.html
```

`find` は現在の PyPI に問い合わせます。オプションを省くと実行環境を使い、`--python 3.13` と指定すると通常版の CPython 3.13.0 として調べます。対象は Windows、macOS 15、Linux（glibc 2.36）の x64 と ARM64 です。

`pins` は `--preview` で通信せずに対象を確認できます。`--fetch` では選択したパッケージ名を公開 PyPI に送ります。`--only 名前` を繰り返して最大25件に絞れます。固定した安定版の一覧が対象で、範囲指定、URL、ハッシュ、環境マーカーなどは拒否します。取得時に候補をすべて `--accept` で承認した場合だけ、新しいファイルに書き出します。

`find` と `pins` の検査結果は一致が **0**、該当する wheel がない場合が **1**、検査未完了が **2** です。対象一覧の表示やコピーの作成が成功した場合も **0** です。`bundle` が作る HTML には、指定した名前と版が入力例として入ります。共有前に内容を確認してください。

## 公開前の確認と PyPI の調査

複数の OS で使うロックファイルを作るとき、[依存関係の解決に一つの wheel のメタデータを使うことがあります](https://docs.astral.sh/uv/reference/internals/resolver/#metadata-consistency)。ビルドした OS によって宣言が違うと、Windows 向けの wheel がロックファイルに載っていても、必要な依存パッケージが抜けることがあります。[小さなサンプルで現象と修正方法を再現できます](examples/lock-replay/)。

Wheel Accord は、どのファイルで何が異なるのかを示し、その差が現れる環境の例を探します。公開前のビルド成果物、PyPI の公開版、`uv.lock` に記録された公開 wheel を調べられます。

```sh
wheelaccord check dist/
wheelaccord check --recursive collected-builds/ -o review.html
wheelaccord check linux/dist/ windows/dist/ macos/dist/ -o audit.json
wheelaccord pypi numpy
wheelaccord pypi numpy==2.3.2 -o summary.md
```

- `check` はオフラインで動きます。**同一プロジェクト・同一バージョンで、ファイル名の異なる wheel を2個以上**指定します。ディレクトリは直下だけを調べます。サブディレクトリも含めるには `-r` を付けます。ソース配布物は対象外です。
- `pypi` は指定した版のうち、PyPI で取り下げられていない wheel をすべて調べます。名前だけなら、対象の wheel がある安定版のうち最も新しい版を選びます。それが1個しかなくても過去の版には戻りません。CI では版を指定すると再現しやすくなります。
- 既定の出力先は標準出力です。`-o` では拡張子から JSON・Markdown・HTML を選び、`--format text|json|markdown|html` を指定するとその形式を優先します。既存のファイルは上書きしません。エラーは標準エラー出力に書きます。

| 終了コード | 結果 | 意味 |
| ---: | --- | --- |
| 0 | `agree` | 比較した wheel で、正規化後の3項目が一致しました。 |
| 0 | `preview` | オフラインで対象を列挙しました。一致の判定はしていません。 |
| 1 | `differ` | 宣言に違いがあります。比較は完了し、レポートを確認できます。 |
| 2 | 比較未完了 | 入力、ファイル数、通信、メタデータ、出力先を確認してください。 |

## uv.lock を調べる

このコマンドには **Python 3.11 以降**が必要です。まず通信せずに対象を確認します。`--only` は複数回指定できます。指定せずに `--fetch` を実行すると、対象になったすべてのプロジェクト名を PyPI に送ります。1回に比較できるのは25リリースまでです。

```sh
wheelaccord lock --preview
wheelaccord lock --fetch --only numpy -o locked.html
```

公開 PyPI 由来で、ロックファイルに複数の wheel が記載された版だけが対象です。`--fetch` を付けると、対象のファイル名とアーカイブの SHA-256 を PyPI の一覧と照合し、別途公開されたメタデータを取得してハッシュを検証します。対象の wheel 本体は取得しません。uv の起動、ロックファイルの書き換え、調査対象パッケージのインストールも行いません。

[再現手順と対象範囲](docs/lockfile.md) · [2つのパッケージを比較した HTML をダウンロード](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-lock.html)

## 公開済みの例

[![OpenMM 8.3.1 の比較画面。macOS 向け8個には、Linux・Windows 向けの8個が宣言する2つの追加機能がありません。](docs/openmm.png)](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-cases.html)

[6件の比較レポートをダウンロード](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-cases.html)し、ブラウザで開いてみてください。OpenMM 8.3.1 では16個の wheel のうち8個だけが `cuda12` と `hip6` を宣言しています。**Browse 6 releases** で 8.5.0 に切り替えると、25個すべてで宣言が一致します。[OpenMM 側の修正](https://github.com/openmm/openmm/pull/5207)は Wheel Accord の開発前に行われました。

## GitHub Actions

各ビルドの成果物を集めた後、公開前にこのステップを追加します。OS ごとにディレクトリが分かれている場合は `recursive: "true"` を使います。

```yaml
- name: Compare wheel dependencies
  id: accord
  uses: AtsukiMC/wheelaccord@v0.3.1
  with:
    path: collected-builds
    recursive: "true"
```

ランナーには Python 3.10 以降、pip、Bash が必要です。Action は一時ディレクトリに[ハッシュを固定した packaging](tools/packaging.txt) を取得し、ジョブの要約に結果を書きます。`status`（`agree`、`differ`、`error`）、`wheel-count`、`group-count`、`report`（JSON のパス）、`html-report`（HTML のパス）を後続ステップで参照できます。

差分がある場合もエラー時もステップは失敗します。[差分が出てもレポートを保存する設定例](docs/actions.md)があります。通信を避けたい場合は、先に単体版を用意し、`python -I -S wheelaccord.pyz check -r collected-builds/` を使います。

## 比較の仕組みと限界

1. ファイル名・配布物の識別情報・Core Metadata を照合します。PyPI では、公開されたメタデータの SHA-256 が同じファイルの中から1件分を取得し、ハッシュを検証します。
2. `Requires-Dist`、`Provides-Extra`、`Requires-Python` を正規化します。ヘッダーの順序や重複、同じ名前の表記ゆれを吸収し、環境条件や意味を持つバージョンの桁数を保ちます。
3. 宣言が一致する wheel をまとめ、各項目がどのグループにあるかを示します。可能な場合は、同じ仮想の CPython 環境を2グループに当てはめて差の例を示します。

**差分が出たら、内容を確認してください。** 同じ意味の条件式でも、書き方によって差分が出ます。一致した場合も、必要なビルドが揃っているか、ネイティブライブラリが動くか、依存関係を最後まで解決できるかは別途確認が必要です。[単一リリース用の JSON スキーマ](docs/report.schema.json)と[ロックファイル用のスキーマ](docs/lock.schema.json)を用意しています。

[PyPI の1,000プロジェクトを調べた記録](study/)では、複数の wheel があった213リリースのうち、158件でメタデータのハッシュが異なりました。正規化した3項目が異なったのは11件で、試した環境では有効な依存関係に変化はありませんでした。[213件すべてを検索できる HTML](https://github.com/AtsukiMC/wheelaccord/releases/download/v0.3.1/wheelaccord-study.html)も公開しています。

## 差分が見つかったら

OS によって依存関係が分かれている場合は、次のコマンドで修正案を確認できます。

```sh
wheelaccord fix dist/
wheelaccord fix dist/ --project pyproject.toml -o review.toml
```

1行目は案の表示だけです。2行目で `pyproject.toml` の修正版を別ファイルに保存します（Python 3.11 以降）。対象は、依存先の違いが OS ごとに分かれ、静的な設定がいずれかのビルドと一致する場合です。意図が分からない条件式やバージョンの衝突などは、[自動修正を止めて確認を求めます](docs/repair.md)。ビルドした OS で依存先を決める処理を取り除き、全対象向けの wheel を作り直して再検査してください。

サンプルの修正後は、すべての wheel に次の2つの依存関係が入ります。インストーラーが対象の環境に合うものを選びます。

```toml
[project]
dependencies = [
  "wa-linux-addon==1.0; sys_platform == 'linux'",
  "wa-win-addon==1.0; sys_platform == 'win32'",
]
```

パッケージ名は[再現用のサンプル](examples/lock-replay/)のものです。マーカーで表せない違いもあるため、意図した仕様を確かめてから修正してください。

[比較規則](docs/comparison.md) · [セキュリティ](SECURITY.md) · [開発への参加](CONTRIBUTING.md) · [変更履歴](CHANGELOG.md) · [MIT ライセンス](LICENSE)
